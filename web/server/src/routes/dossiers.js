// Routes for company dossiers: saved documents, your position, and the Buy/Hold/Sell/Wait assessment.
import { Router } from 'express';
import { HttpError } from '../lib/http.js';
import { lookup } from '../lib/kmiParser.js';
import { derive } from '../lib/reportExtractor.js';
import { evaluate } from '../lib/verdict.js';
import { runChecks } from '../lib/checks.js';
import {
  safeTicker, emptyDossier, buildMetrics, addDocument, removeDocument, setPosition, pickLatest, periodYear,
  confirmationSummary,
} from '../lib/dossier.js';

function tickerParam(req) {
  const ticker = safeTicker(req.params.ticker);
  if (!ticker) throw new HttpError(400, 'Invalid ticker (use letters and numbers, e.g. EFERT).');
  return ticker;
}

/** Add the derived ratios so the browser can show a summary table without redoing the maths. */
function present(dossier) {
  const documents = [...dossier.documents]
    .sort((a, b) => periodYear(b.period) - periodYear(a.period) || b.added.localeCompare(a.added))
    .map((d) => ({ ...d, summary: derive(d.metrics), confirmation: confirmationSummary(d.metrics) }));
  return { ...dossier, documents };
}

export function dossierRoutes({ store }) {
  const router = Router();

  router.get('/', async (_req, res) => {
    const all = await store.listDossiers();
    res.json({ dossiers: all.map((d) => ({ ticker: d.ticker, documentCount: d.documents.length })) });
  });

  router.get('/:ticker', async (req, res) => {
    const ticker = tickerParam(req);
    const dossier = (await store.getDossier(ticker)) ?? emptyDossier(ticker);
    res.json({ dossier: present(dossier), kmiRow: lookup(await store.getKmi(), ticker) });
  });

  router.post('/:ticker/documents', async (req, res) => {
    const ticker = tickerParam(req);
    const { kind, period, filename, scope, items } = req.body ?? {};
    if (!['annual', 'quarterly'].includes(kind)) throw new HttpError(400, 'kind must be "annual" or "quarterly".');
    if (!String(period ?? '').trim()) throw new HttpError(400, 'Enter the period (for example FY2025).');
    const { metrics, problems } = buildMetrics(items);
    if (problems.length) throw new HttpError(400, problems[0], problems);
    if (!Object.keys(metrics).length) throw new HttpError(400, 'Nothing to save: no figures were provided.');
    const current = (await store.getDossier(ticker)) ?? emptyDossier(ticker);
    const { dossier, doc } = addDocument(current, { kind, period, filename, scope: scope === 'consolidated' ? 'consolidated' : 'standalone', metrics });
    await store.saveDossier(dossier);
    res.status(201).json({
      document: { ...doc, summary: derive(doc.metrics), confirmation: confirmationSummary(doc.metrics) },
      checks: runChecks(doc.metrics),
    });
  });

  router.delete('/:ticker/documents/:id', async (req, res) => {
    const ticker = tickerParam(req);
    const current = await store.getDossier(ticker);
    if (!current) throw new HttpError(404, 'No saved documents for this ticker.');
    await store.saveDossier(removeDocument(current, req.params.id));
    res.status(204).end();
  });

  router.put('/:ticker/position', async (req, res) => {
    const ticker = tickerParam(req);
    const current = (await store.getDossier(ticker)) ?? emptyDossier(ticker);
    const saved = await store.saveDossier(setPosition(current, req.body?.shares, req.body?.avgPrice));
    res.json({ position: saved.position });
  });

  router.post('/:ticker/assess', async (req, res) => {
    const ticker = tickerParam(req);
    const dossier = (await store.getDossier(ticker)) ?? emptyDossier(ticker);
    const kmiRow = lookup(await store.getKmi(), ticker);
    const body = req.body ?? {};
    const price = Number(body.price) > 0 ? Number(body.price) : null;
    const position = {
      shares: body.shares !== undefined ? Number(body.shares) || 0 : dossier.position?.shares ?? 0,
      avgPrice: body.avgPrice !== undefined ? Number(body.avgPrice) || null : dossier.position?.avgPrice ?? null,
    };
    const verdict = evaluate({
      annual: pickLatest(dossier.documents, 'annual'),
      quarterly: pickLatest(dossier.documents, 'quarterly'),
      kmiRow,
      price,
      position,
      rules: body.rules,
    });
    res.json({ ticker, verdict });
  });

  return router;
}
