// Routes for annual / quarterly reports: read a document and suggest the figures in it.
//
// Two kinds of file arrive here. A text PDF can be read directly. A scanned one holds only pictures
// of pages, so it goes through OCR: the person says which pages hold the statements, those pages are
// read, and every figure comes back with a picture of the line it came from plus arithmetic checks.
import { Router } from 'express';
import multer from 'multer';
import { randomUUID } from 'node:crypto';
import { extractPages, readableTextProblem, splitPastedText } from '../lib/pdfText.js';
import { extractFindings } from '../lib/reportExtractor.js';
import { runChecks, classifyFindings } from '../lib/checks.js';
import { ocrPages, findStatementPages, cropLines, parsePageSpec } from '../lib/ocr.js';
import { HttpError } from '../lib/http.js';

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 120 * 1024 * 1024 } });
const normalizePrefer = (v) => (v === 'consolidated' ? 'consolidated' : 'standalone');

/** Figures as the checks want them: { metric: { current, prior } }. */
const asFigures = (findings) => Object.fromEntries(findings.map((f) => [f.metric, f]));

/**
 * Add, to every extraction result, how far each figure is already confirmed and how much is left
 * for the person to check. The screen uses this to show only what genuinely needs their eyes.
 */
function withReview(findings, { fromOcr = false } = {}) {
  const classified = classifyFindings(findings, { fromOcr });
  const needsReview = classified.filter((f) => f.needsReview);
  return {
    findings: classified,
    checks: runChecks(asFigures(classified)),
    review: {
      total: classified.length,
      confirmed: classified.length - needsReview.length,
      needsReview: needsReview.map((f) => f.metric),
    },
  };
}

export function reportRoutes({ cache }) {
  const router = Router();

  // Step 1: take the file. A readable PDF is extracted at once; a scan is held for OCR.
  router.post('/extract', upload.single('file'), async (req, res) => {
    const prefer = normalizePrefer(req.body?.prefer);
    const uploadId = randomUUID().slice(0, 12);

    if (!req.file) {
      const text = req.body?.text;
      if (typeof text !== 'string' || !text.trim()) {
        throw new HttpError(400, 'Send a PDF file (field "file") or pasted text (field "text").');
      }
      const pages = splitPastedText(text);
      cache.set(uploadId, { pages, filename: 'pasted text' });
      const { findings, warnings } = extractFindings(pages, prefer);
      return res.json({
        uploadId, filename: 'pasted text', pageCount: pages.length, prefer, warnings,
        ...withReview(findings),
      });
    }

    const filename = req.file.originalname;
    const pages = await extractPages(req.file.buffer);
    const problem = readableTextProblem(pages);

    if (problem) {
      // A scan. Keep the file so pages can be found and read without uploading it again.
      cache.set(uploadId, { buffer: req.file.buffer, filename, pageCount: pages.length });
      return res.json({
        uploadId, filename, pageCount: pages.length, prefer, scanned: true, reason: problem,
        findings: [], warnings: [], checks: [],
      });
    }

    cache.set(uploadId, { pages, filename });
    const { findings, warnings } = extractFindings(pages, prefer);
    return res.json({
      uploadId, filename, pageCount: pages.length, prefer, warnings,
      ...withReview(findings),
    });
  });

  // Step 2a (scans only): work out which pages hold the statements. A rough pass, about a second a page.
  router.post('/:uploadId/find', async (req, res) => {
    const entry = cache.get(req.params.uploadId);
    if (!entry?.buffer) throw new HttpError(404, 'That upload is no longer in memory. Upload the file again.');
    const found = await findStatementPages(entry.buffer);
    res.json(found);
  });

  // Step 2b (scans only): read the chosen pages properly and suggest the figures on them.
  router.post('/:uploadId/ocr', async (req, res) => {
    const entry = cache.get(req.params.uploadId);
    if (!entry?.buffer) throw new HttpError(404, 'That upload is no longer in memory. Upload the file again.');

    const wanted = parsePageSpec(req.body?.pages, entry.pageCount);
    if (!wanted.length) {
      throw new HttpError(400, `Enter which pages hold the statements, for example 9-12 (this file has ${entry.pageCount} pages).`);
    }
    if (wanted.length > 40) {
      throw new HttpError(400, `That is ${wanted.length} pages, which would take several minutes. `
        + 'Choose up to 40 — the figures are almost always on the statements and a few note pages.');
    }

    const prefer = normalizePrefer(req.body?.prefer);
    const read = await ocrPages(entry.buffer, wanted);
    const { findings, warnings } = extractFindings(read.map((p) => p.text), prefer);

    // findings.page counts within the pages we read; turn it back into the real page number,
    // then cut each figure's line out of the scan so it can be checked against the picture.
    const byPage = new Map();
    for (const f of findings) {
      f.page = read[f.page - 1]?.page ?? f.page;
      if (!byPage.has(f.page)) byPage.set(f.page, []);
      byPage.get(f.page).push(f.line);
    }
    for (const [pageNo, lines] of byPage) {
      const page = read.find((p) => p.page === pageNo);
      const crops = await cropLines(page, lines);
      for (const f of findings) if (f.page === pageNo) f.crop = crops.get(f.line) ?? null;
    }

    const confidence = Math.round(read.reduce((s, p) => s + p.confidence, 0) / read.length);
    const reviewed = withReview(findings, { fromOcr: true });
    res.json({
      uploadId: req.params.uploadId,
      filename: entry.filename,
      pagesRead: wanted,
      ocr: true,
      confidence,
      prefer,
      ...reviewed,
      findings: reviewed.findings.map((f) => ({ ...f, confidence: 'low', fromOcr: true })),
      warnings: [
        `Read by OCR from a scan at ${confidence}% confidence. `
        + (reviewed.review.needsReview.length
          ? `${reviewed.review.confirmed} of ${reviewed.review.total} figures already prove each other; `
            + `${reviewed.review.needsReview.length} need checking against the picture.`
          : 'Every figure is confirmed by the arithmetic.'),
        ...warnings,
      ],
    });
  });

  // Re-run on an already uploaded text document (for example after switching to consolidated).
  router.post('/:uploadId/extract', async (req, res) => {
    const entry = cache.get(req.params.uploadId);
    if (!entry?.pages) throw new HttpError(404, 'That upload is no longer in memory. Upload the file again.');
    const prefer = normalizePrefer(req.body?.prefer);
    const { findings, warnings } = extractFindings(entry.pages, prefer);
    res.json({
      uploadId: req.params.uploadId,
      filename: entry.filename,
      pageCount: entry.pages.length,
      prefer,
      warnings,
      ...withReview(findings),
    });
  });

  return router;
}
