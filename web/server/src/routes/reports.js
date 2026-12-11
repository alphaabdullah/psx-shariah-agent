// Routes for annual / quarterly reports: read a document and suggest the figures in it.
import { Router } from 'express';
import multer from 'multer';
import { randomUUID } from 'node:crypto';
import { extractFindings } from '../lib/reportExtractor.js';
import { HttpError } from '../lib/http.js';
import { pagesFromRequest } from './kmi.js';

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 120 * 1024 * 1024 } });
const normalizePrefer = (v) => (v === 'consolidated' ? 'consolidated' : 'standalone');

export function reportRoutes({ cache }) {
  const router = Router();

  // Upload once: read the pages, remember them, and return the suggested figures.
  router.post('/extract', upload.single('file'), async (req, res) => {
    const { pages, filename } = await pagesFromRequest(req);
    const prefer = normalizePrefer(req.body?.prefer);
    const uploadId = randomUUID().slice(0, 12);
    cache.set(uploadId, { pages, filename });
    const { findings, warnings } = extractFindings(pages, prefer);
    res.json({ uploadId, filename, pageCount: pages.length, prefer, findings, warnings });
  });

  // Re-run on an already uploaded document (for example after switching to consolidated statements).
  router.post('/:uploadId/extract', async (req, res) => {
    const entry = cache.get(req.params.uploadId);
    if (!entry) throw new HttpError(404, 'That upload is no longer in memory. Upload the file again.');
    const prefer = normalizePrefer(req.body?.prefer);
    const { findings, warnings } = extractFindings(entry.pages, prefer);
    res.json({ uploadId: req.params.uploadId, filename: entry.filename, pageCount: entry.pages.length, prefer, findings, warnings });
  });

  return router;
}
