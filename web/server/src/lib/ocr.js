// Reading scanned (image-only) PDFs.
//
// A scanned page holds no text, only a picture of one. So we draw the page as an image and hand it
// to Tesseract, a free OCR engine that runs on this computer. Tesseract gives back each word and
// where it sat on the page, which is the same thing a text PDF gives us, so everything downstream
// (line building, figure extraction, verdicts) carries on unchanged.
//
// OCR is never perfect. Expect the occasional dropped or misread number, which is why every figure
// is checked by lib/checks.js and confirmed by the person before anything is saved.
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs';
import { createWorker } from 'tesseract.js';

const DPI = 200;              // enough detail for typed text; higher is slower for little gain
const FIND_DPI = 110;         // rough pass when looking for the statement pages
const STATEMENT_WORDS = /(statement of|income statement|balance sheet|profit (?:or|and) loss|cash flows?|financial position|comprehensive income)/i;

/**
 * A statement page carries its name as a heading: short, and usually in capitals. Notes pages
 * mention the same words inside sentences ("...the fair value of cash flows..."), which is why
 * matching the words alone pulls in half the report.
 */
function looksLikeHeading(line) {
  if (!line || line.length > 60) return false;
  const letters = line.replace(/[^A-Za-z]/g, '');
  if (letters.length < 6) return false;
  const capitals = line.replace(/[^A-Z]/g, '').length / letters.length;
  return capitals >= 0.6;
}

/** "9-12" or "9,10,14" -> [9,10,11,12]. Anything unparseable is ignored. */
export function parsePageSpec(spec, maxPage = Infinity) {
  const out = new Set();
  for (const part of String(spec ?? '').split(',')) {
    const range = part.trim().match(/^(\d+)\s*-\s*(\d+)$/);
    if (range) {
      const from = Number(range[1]);
      const to = Number(range[2]);
      for (let n = from; n <= Math.min(to, from + 199); n += 1) out.add(n);
    } else if (/^\d+$/.test(part.trim())) {
      out.add(Number(part.trim()));
    }
  }
  return [...out].filter((n) => n >= 1 && n <= maxPage).sort((a, b) => a - b);
}

async function openPdf(buffer) {
  const task = getDocument({ data: new Uint8Array(buffer), verbosity: 0 });
  return { pdf: await task.promise, close: () => task.destroy() };
}

async function renderPage(pdf, n, dpi) {
  const page = await pdf.getPage(n);
  const viewport = page.getViewport({ scale: dpi / 72 });
  const canvas = createCanvas(Math.ceil(viewport.width), Math.ceil(viewport.height));
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  await page.render({ canvasContext: ctx, viewport, canvas }).promise;
  return canvas;
}

/** Every line Tesseract found on a page, with the box it occupied. */
function linesFrom(data) {
  const lines = [];
  for (const block of data.blocks ?? []) {
    for (const para of block.paragraphs ?? []) {
      for (const line of para.lines ?? []) {
        const text = (line.text ?? '').replace(/\s+/g, ' ').trim();
        if (text) lines.push({ text, bbox: line.bbox, confidence: line.confidence ?? null });
      }
    }
  }
  return lines;
}

let workerPromise = null;
/** One OCR worker is reused for the life of the server: starting one costs about a second. */
async function getWorker() {
  if (!workerPromise) {
    const options = { logger: () => {} };
    if (process.env.TESSDATA_PATH) Object.assign(options, { langPath: process.env.TESSDATA_PATH, gzip: false });
    workerPromise = createWorker('eng', 1, options).catch((err) => {
      workerPromise = null;
      throw new Error(
        'Could not start the OCR engine. The first run downloads a language file, so this computer '
        + `needs to be online once. (${err.message})`,
      );
    });
  }
  return workerPromise;
}

export async function stopOcr() {
  if (!workerPromise) return;
  const worker = await workerPromise.catch(() => null);
  workerPromise = null;
  if (worker) await worker.terminate();
}

/**
 * Read the given pages of a scanned PDF.
 * Returns page text in the same shape the text-PDF reader produces, plus the line boxes and the
 * rendered images, which are kept so a figure can be shown beside a picture of its own line.
 */
export async function ocrPages(buffer, pageNumbers, { onProgress } = {}) {
  const { pdf, close } = await openPdf(buffer);
  const worker = await getWorker();
  const pages = [];
  try {
    for (const [index, n] of pageNumbers.entries()) {
      onProgress?.({ done: index, total: pageNumbers.length, page: n });
      const canvas = await renderPage(pdf, n, DPI);
      const image = canvas.toBuffer('image/png');
      const { data } = await worker.recognize(image, {}, { blocks: true, text: true });
      pages.push({
        page: n,
        text: data.text ?? '',
        confidence: Math.round(data.confidence ?? 0),
        lines: linesFrom(data),
        image,
        width: canvas.width,
        height: canvas.height,
      });
    }
  } finally {
    await close();
  }
  return pages;
}

/** A quick, rough pass over every page to work out where the financial statements are. */
export async function findStatementPages(buffer, { onProgress } = {}) {
  const { pdf, close } = await openPdf(buffer);
  const worker = await getWorker();
  const statements = [];
  const others = [];
  try {
    for (let n = 1; n <= pdf.numPages; n += 1) {
      onProgress?.({ done: n - 1, total: pdf.numPages, page: n });
      const canvas = await renderPage(pdf, n, FIND_DPI);
      const { data } = await worker.recognize(canvas.toBuffer('image/png'));
      const lines = (data.text ?? '').split('\n').map((l) => l.trim()).filter(Boolean);
      const figures = lines.filter((l) => (l.match(/\d[\d,]{2,}/g) || []).length >= 2).length;
      const heading = lines.slice(0, 6).find((l) => STATEMENT_WORDS.test(l) && looksLikeHeading(l));
      if (heading && figures >= 2) statements.push({ page: n, figures, heading: heading.slice(0, 60) });
      else if (figures >= 3) others.push({ page: n, figures });
    }
  } finally {
    await close();
  }
  return { pageCount: pdf.numPages, statements, others: others.map((o) => o.page) };
}

/**
 * Cut the given lines out of a page image, so each figure can be checked against the scan itself.
 * The page image is decoded once and every requested line cropped from it.
 * Returns a Map of line text -> PNG data URL. Lines that cannot be located are left out.
 */
export async function cropLines(page, lineTexts) {
  const crops = new Map();
  if (!page?.image || !lineTexts?.length) return crops;
  const image = await loadImage(page.image);

  for (const lineText of new Set(lineTexts)) {
    const wanted = String(lineText).replace(/\s+/g, ' ').trim().toLowerCase();
    if (!wanted) continue;
    const key = wanted.slice(0, 25);
    const match = page.lines.find((l) => l.text.toLowerCase().includes(key))
      ?? page.lines.find((l) => wanted.includes(l.text.toLowerCase().slice(0, 25)));
    if (!match?.bbox) continue;

    const pad = 8;
    const top = Math.max(0, match.bbox.y0 - pad);
    const height = Math.min(page.height - top, (match.bbox.y1 - match.bbox.y0) + pad * 2);
    if (height <= 2) continue;

    // Full page width, so the figure columns on the right are included and not just the label.
    const canvas = createCanvas(page.width, height);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, canvas.width, height);
    ctx.drawImage(image, 0, top, page.width, height, 0, 0, page.width, height);
    crops.set(lineText, `data:image/png;base64,${canvas.toBuffer('image/png').toString('base64')}`);
  }
  return crops;
}
