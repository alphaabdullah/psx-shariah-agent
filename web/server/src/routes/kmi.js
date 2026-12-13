// Routes for the Shariah list (PSX KMI notices).
import { Router } from 'express';
import multer from 'multer';
import { extractPages, readableTextProblem, splitPastedText } from '../lib/pdfText.js';
import { parseKmiPages, lookup, noticeNumber } from '../lib/kmiParser.js';
import { HttpError } from '../lib/http.js';
import { safeTicker } from '../lib/dossier.js';

const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 120 * 1024 * 1024 } });

export async function pagesFromRequest(req) {
  if (req.file) {
    const pages = await extractPages(req.file.buffer);
    const problem = readableTextProblem(pages);
    if (problem) throw new HttpError(422, problem);
    return { pages, filename: req.file.originalname };
  }
  const text = req.body?.text;
  if (typeof text === 'string' && text.trim()) return { pages: splitPastedText(text), filename: 'pasted text' };
  throw new HttpError(400, 'Send a PDF file (field "file") or pasted text (field "text").');
}

export function kmiRoutes({ store }) {
  const router = Router();

  router.get('/', async (_req, res) => {
    res.json({ table: await store.getKmi() });
  });

  // Read a notice and show what was found, without saving anything yet.
  router.post('/preview', upload.single('file'), async (req, res) => {
    const { pages, filename } = await pagesFromRequest(req);
    const table = parseKmiPages(pages);
    const warnings = [];
    if (table.meta.rows === 0) {
      warnings.push(
        'No Shariah ratios table found in this file. It looks like an index-constituent notice (a list of companies and their weights). '
        + 'The file you need is the "Re-composition of KMI" notice that contains the compliance table: ticker, debt/assets, non-compliant investments and income, illiquid assets, and a final Shariah status for every company.',
      );
    } else if (table.meta.rows < 100) {
      warnings.push('Fewer rows than expected. Check this is the notice with the full ratios table.');
    }
    const stated = table.meta.statedConstituents;
    if (stated) {
      warnings.push(`The notice states ${stated} index constituents; this file shows ${table.meta.compliant} compliant rows (the index count can differ slightly, for example ETFs and REITs). Spot-check a few names.`);
    }
    // Cross-check: the index constituents are the compliant companies, REITs and Islamic financial
    // institutions. Compliant ETFs are listed in the table but are not index constituents.
    const notes = [];
    if (stated) {
      const compliantEtfs = table.rows.filter((r) => r.status === 'Compliant' && r.kind === 'ETF').length;
      const constituents = table.meta.compliant - compliantEtfs;
      if (constituents === stated) {
        notes.push(`Cross-check passed: ${constituents} compliant companies, REITs and Islamic financial institutions, which matches the ${stated} constituents stated in the notice (${compliantEtfs} compliant ETF${compliantEtfs === 1 ? ' is' : 's are'} listed but not index constituents).`);
        warnings.length = 0;
      }
    }

    const saved = await store.getKmi();
    const newer = noticeNumber(table.meta);
    const current = noticeNumber(saved?.meta);
    if (newer != null && current != null && newer < current) {
      warnings.push(`This notice (${table.meta.noticeNo}) looks older than the saved list (${saved.meta.noticeNo}). Saving it would replace the newer list.`);
    }
    res.json({ filename, table, warnings, notes });
  });

  // Save the previewed table as the current Shariah list.
  router.put('/', async (req, res) => {
    const table = req.body?.table;
    const valid = table && Array.isArray(table.rows) && table.rows.length > 0 && table.rows.every((r) => r.ticker && r.status);
    if (!valid) throw new HttpError(400, 'Nothing to save: send the table returned by the preview.');
    const saved = await store.saveKmi({ meta: table.meta ?? {}, rows: table.rows, kmi30: table.kmi30 ?? [] });
    res.json({ meta: saved.meta, savedAt: saved.savedAt });
  });

  router.get('/:ticker', async (req, res) => {
    const ticker = safeTicker(req.params.ticker);
    if (!ticker) throw new HttpError(400, 'Invalid ticker.');
    const row = lookup(await store.getKmi(), ticker);
    if (!row) throw new HttpError(404, `${ticker} is not in the saved Shariah list.`);
    res.json(row);
  });

  return router;
}
