// Plain functions that change a "dossier" (everything saved about one company).
// They take a dossier and return a new one; saving is the store's job. Keeping logic separate from
// the database makes it easy to test.

import { randomUUID } from 'node:crypto';
import { METRIC_KEYS, PER_SHARE_METRICS, METRICS, withPkr } from './reportExtractor.js';
import { CONFIRMATION, provenFigures } from './checks.js';

export const VALID_UNITS = ['thousand', 'million', 'billion', 'crore', 'rupees'];
export const TICKER_RE = /^[A-Z0-9_-]{1,12}$/;

export function safeTicker(raw) {
  const t = String(raw ?? '').toUpperCase().trim();
  return TICKER_RE.test(t) ? t : null;
}

export function emptyDossier(ticker) {
  return { ticker, documents: [], position: { shares: null, avgPrice: null }, notes: [] };
}

/** "FY2025" -> 2025, "Q1 FY26" -> 2026, "Dec 2024" -> 2024. Used to find the latest document. */
export function periodYear(label = '') {
  const found = [...String(label).matchAll(/(20\d{2}|\b\d{2}\b)/g)].map((m) => Number(m[1]));
  if (!found.length) return 0;
  const y = found[found.length - 1];
  return y < 100 ? y + 2000 : y;
}

export function pickLatest(documents, kind) {
  const docs = documents.filter((d) => d.kind === kind);
  if (!docs.length) return null;
  return docs.reduce((best, d) => {
    const a = [periodYear(d.period), d.added];
    const b = [periodYear(best.period), best.added];
    return a[0] > b[0] || (a[0] === b[0] && a[1] > b[1]) ? d : best;
  });
}

/**
 * Turn the rows the user confirmed in the browser into stored metrics.
 * Returns { metrics, problems }. Plain-rupee values are recalculated here, never trusted from the browser.
 */
export function buildMetrics(items = []) {
  const metrics = {};
  const problems = [];
  for (const item of items) {
    if (!item || item.keep === false || !METRIC_KEYS.includes(item.metric)) continue;
    const current = item.current === '' || item.current == null ? NaN : Number(item.current);
    if (!Number.isFinite(current)) continue;
    const perShare = PER_SHARE_METRICS.has(item.metric);
    const unit = item.unit && item.unit !== 'unknown' ? String(item.unit) : null;
    if (!perShare && !unit) {
      problems.push(`Set a unit for '${item.metric}' (thousand / million / rupees).`);
      continue;
    }
    if (unit && !VALID_UNITS.includes(unit)) {
      problems.push(`Unknown unit '${unit}' for '${item.metric}'.`);
      continue;
    }
    const prior = item.prior === '' || item.prior == null || !Number.isFinite(Number(item.prior)) ? null : Number(item.prior);
    metrics[item.metric] = withPkr({
      metric: item.metric,
      label: METRICS[item.metric]?.label ?? 'Dividend per share',
      current,
      prior,
      unit: perShare ? null : unit,
      page: Number.isFinite(Number(item.page)) && item.page !== null && item.page !== '' ? Number(item.page) : null,
      line: String(item.line ?? 'entered manually').slice(0, 300),
      scope: String(item.scope ?? 'standalone'),
      confidence: String(item.confidence ?? 'manual'),
      perShare,
      // How this number came to be trusted. The browser may only claim 'reviewed' (you looked at
      // it) or 'unchecked'; 'cross-checked' is worked out again on the server below, because a
      // claim of proof has to be proof, not something the page asserted.
      confirmation: item.confirmation === CONFIRMATION.REVIEWED
        ? CONFIRMATION.REVIEWED
        : (item.manual ? CONFIRMATION.REVIEWED : CONFIRMATION.UNCHECKED),
      confirmedAt: new Date().toISOString(),
    });
  }
  // Figures that prove each other need no human confirmation, so upgrade them here where the
  // whole set is visible. Done last, and on the server, so it cannot be claimed from the browser.
  for (const metric of provenFigures(metrics)) {
    if (metrics[metric] && metrics[metric].confirmation === CONFIRMATION.UNCHECKED) {
      metrics[metric].confirmation = CONFIRMATION.CROSS_CHECKED;
    }
  }
  return { metrics, problems };
}

/** Summary of how well confirmed a saved document is. */
export function confirmationSummary(metrics = {}) {
  const counts = { 'cross-checked': 0, 'exact-match': 0, reviewed: 0, unchecked: 0 };
  for (const figure of Object.values(metrics)) {
    const level = figure?.confirmation ?? CONFIRMATION.UNCHECKED;
    if (level in counts) counts[level] += 1;
  }
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  return { ...counts, total, trusted: total - counts.unchecked };
}

/** Add a document; the same kind + period replaces the older copy instead of duplicating it. */
export function addDocument(dossier, { kind, period, filename, scope, metrics, note = '' }) {
  const doc = {
    id: randomUUID().slice(0, 8),
    kind,
    period: String(period).trim(),
    filename: filename || 'pasted text',
    scope,
    added: new Date().toISOString(),
    metrics,
    note,
  };
  const kept = dossier.documents.filter((d) => !(d.kind === kind && d.period.toLowerCase() === doc.period.toLowerCase()));
  return { dossier: { ...dossier, documents: [...kept, doc] }, doc };
}

export function removeDocument(dossier, id) {
  return { ...dossier, documents: dossier.documents.filter((d) => d.id !== id) };
}

export function setPosition(dossier, shares, avgPrice) {
  const s = Number(shares);
  const a = Number(avgPrice);
  return {
    ...dossier,
    position: { shares: Number.isFinite(s) && s > 0 ? s : null, avgPrice: Number.isFinite(a) && a > 0 ? a : null },
  };
}
