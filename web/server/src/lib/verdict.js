// Buy / Hold / Sell / Wait view from a company's saved documents.
// A transparent checklist, NOT a prediction: every factor shows the number it used.
// Missing data never counts for or against a company; it only lowers confidence, and too little data gives WAIT.

import { derive } from './reportExtractor.js';

export const DEFAULT_RULES = {
  buyScorePct: 70, // at or above: BUY (not owned) / HOLD (owned)
  holdScorePct: 45, // at or above: HOLD (owned) / WAIT (not owned)
  sellScorePct: 30, // below (owned): SELL
  profitGrowthGoodPct: 10,
  profitGrowthBadPct: -10,
  debtToEquityGood: 0.5,
  debtToEquityOk: 1.0,
  minInterestCover: 2.0,
  peGood: 10,
  peOk: 15,
  minFactorsWithData: 4,
};

const fmt = (x, digits = 1) =>
  x == null || Number.isNaN(x) ? 'n/a' : Number(x).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const millions = (x) => (x == null ? null : x / 1e6);

/**
 * annual / quarterly: saved documents ({ period, metrics }) or null
 * kmiRow: the company's row from the imported KMI notice, or null
 * position: { shares, avgPrice } or null
 */
export function evaluate({ annual, quarterly, kmiRow, price, position, rules }) {
  const r = { ...DEFAULT_RULES, ...(rules || {}) };
  const shares = position?.shares || 0;
  const avg = position?.avgPrice;
  const holding = shares > 0;
  const warnings = [];
  const factors = [];
  const basis = { annual: annual?.period ?? null, quarterly: quarterly?.period ?? null };

  // 1) Shariah gate -------------------------------------------------------------------------
  const status = kmiRow?.status;
  let gate;
  if (!kmiRow) {
    gate = 'unknown';
    warnings.push('Not found in the imported KMI list; Shariah status cannot be confirmed.');
  } else if (status === 'Compliant') {
    gate = 'pass';
    const income = kmiRow.nonCompliantIncomePct;
    if (income) {
      const tag = kmiRow.provisionalPurification ? 'provisional ' : '';
      warnings.push(`Purify dividends: PSX's ${tag}non-compliant income ratio is ${income.toFixed(2)}% (give that share of each dividend to charity).`);
    }
    if (kmiRow.hasExceptionNote) warnings.push("PSX applied an exception/relaxation to this company (see the notice's footnotes).");
  } else if (status === 'Non-Compliant') {
    gate = 'fail';
  } else {
    gate = 'unknown';
    warnings.push('PSX gave no Shariah opinion (no recent financials); treat as not verified.');
  }
  factors.push({
    name: 'Shariah status (PSX-KMI)',
    status: gate === 'pass' ? 'good' : gate === 'fail' ? 'bad' : 'missing',
    points: 0,
    maxPoints: 0,
    detail: `${status || 'not in list'}${kmiRow?.ratingStars ? `, rating ${kmiRow.ratingStars}★` : ''}`,
  });

  // 2) Fundamentals from the newest annual report ---------------------------------------------
  const ratios = annual ? derive(annual.metrics) : {};
  if (!annual) warnings.push('No annual report imported yet.');
  if (quarterly && annual && quarterly.period !== annual.period) {
    const q = derive(quarterly.metrics);
    if (q.profitGrowthPct != null) warnings.push(`Latest quarterly (${quarterly.period}): profit ${fmt(q.profitGrowthPct)}% vs prior period.`);
    if ((q.profitAfterTax ?? 0) < 0) warnings.push(`Latest quarterly (${quarterly.period}) shows a loss.`);
  }

  const add = (name, value, good, ok, detail, max) => {
    if (value == null) factors.push({ name, status: 'missing', points: 0, maxPoints: 0, detail: 'not available' });
    else if (good) factors.push({ name, status: 'good', points: max, maxPoints: max, detail });
    else if (ok) factors.push({ name, status: 'ok', points: max / 2, maxPoints: max, detail });
    else factors.push({ name, status: 'bad', points: 0, maxPoints: max, detail });
  };

  const pat = ratios.profitAfterTax ?? null;
  add('Profitable', pat, (pat ?? 0) > 0, false, `profit after tax ${fmt(millions(pat), 0)}m PKR`, 2);

  const pg = ratios.profitGrowthPct ?? null;
  const patPrior = annual?.metrics?.profitAfterTax?.priorPkr ?? null;
  const turnaround = pat != null && pat > 0 && patPrior != null && patPrior <= 0;
  add('Profit growth', pg != null ? pg : turnaround ? 1 : null,
    turnaround || (pg != null && pg >= r.profitGrowthGoodPct),
    pg != null && pg > r.profitGrowthBadPct,
    turnaround ? 'turnaround from a loss' : `${fmt(pg)}% vs prior year`, 2);

  const rg = ratios.revenueGrowthPct ?? null;
  add('Revenue growth', rg, (rg ?? 0) >= 0, false, `${fmt(rg)}% vs prior year`, 1);

  const de = ratios.debtToEquity ?? null;
  const ic = ratios.interestCover ?? null;
  const coverOk = ic == null || ic >= r.minInterestCover;
  add('Borrowings', de, de != null && de <= r.debtToEquityGood && coverOk, de != null && de <= r.debtToEquityOk && coverOk,
    `debt/equity ${fmt(de, 2)}, interest cover ${fmt(ic)}x`, 2);

  const ocf = ratios.operatingCashFlow ?? null;
  add('Operating cash flow', ocf, (ocf ?? 0) > 0, false, `${fmt(millions(ocf), 0)}m PKR`, 1);

  const dps = ratios.dividendPerShare ?? null;
  add('Dividend', dps, (dps ?? 0) > 0, false, `Rs ${fmt(dps, 2)} per share (from report text; confirm)`, 1);

  const eps = ratios.eps ?? null;
  const pe = price && eps != null && eps > 0 ? price / eps : null;
  if (price && eps != null && eps <= 0) warnings.push('EPS is zero or negative, so P/E is not meaningful.');
  add('Valuation (P/E)', pe, pe != null && pe <= r.peGood, pe != null && pe <= r.peOk, `P/E ${fmt(pe)} at Rs ${fmt(price, 2)}`, 2);
  if (!price) warnings.push('No price entered, so valuation is skipped.');
  basis.price = price ?? null;
  basis.pe = pe;
  basis.ratios = Object.fromEntries(Object.entries(ratios).filter(([, v]) => v != null));

  const fundamentals = factors.slice(1);
  const available = fundamentals.filter((f) => f.status !== 'missing');
  const maxPoints = available.reduce((s, f) => s + f.maxPoints, 0);
  const pct = maxPoints ? (available.reduce((s, f) => s + f.points, 0) / maxPoints) * 100 : null;
  const coverage = available.length / Math.max(fundamentals.length, 1);
  const confidence = coverage >= 0.85 ? 'high' : coverage >= 0.6 ? 'medium' : 'low';
  const redFlag = (pat != null && pat < 0 && ocf != null && ocf <= 0) || (ic != null && ic < 1.0);
  if (redFlag) warnings.push('Red flag: losses with weak cash flow, or profit does not cover interest.');

  // 3) Decide -----------------------------------------------------------------------------------
  let action;
  let headline;
  if (gate === 'fail') {
    action = holding ? 'SELL' : 'AVOID';
    headline = holding
      ? 'Not Shariah-compliant per PSX: exit the position and purify dividends received.'
      : 'Not Shariah-compliant per PSX: do not buy.';
  } else if (gate === 'unknown') {
    action = 'WAIT';
    headline = 'Shariah status cannot be confirmed from the imported list; verify before acting.';
  } else if (available.length < r.minFactorsWithData || pct == null) {
    action = 'WAIT';
    headline = 'Not enough report data to judge; import the annual report (and latest quarterly).';
  } else if (holding) {
    if (redFlag || pct < r.sellScorePct) {
      action = 'SELL';
      headline = 'Fundamentals look weak against your own thresholds; consider reducing or exiting.';
    } else if (pct >= r.buyScorePct) {
      action = 'HOLD';
      headline = `Strong fundamentals; holding is supported${pe != null && pe <= r.peGood ? ' (valuation allows adding).' : '.'}`;
    } else if (pct >= r.holdScorePct) {
      action = 'HOLD';
      headline = 'Acceptable fundamentals; keep, but do not add on this evidence.';
    } else {
      action = 'WAIT';
      headline = 'Mixed to weak; hold off adding and re-check at the next quarterly.';
    }
  } else if (redFlag) {
    action = 'AVOID';
    headline = 'Red flag in the numbers; stay out for now.';
  } else if (pct >= r.buyScorePct) {
    action = 'BUY';
    headline = 'Strong fundamentals and valuation by your thresholds.';
  } else if (pct >= r.holdScorePct) {
    action = 'WAIT';
    headline = 'Decent but not compelling; wait for a better price or stronger numbers.';
  } else {
    action = 'AVOID';
    headline = 'Weak against your thresholds.';
  }

  if (holding && avg && price) basis.unrealizedPnlPct = Math.round(((price - avg) / avg) * 10000) / 100;
  return { action, headline, scorePct: pct == null ? null : Math.round(pct * 10) / 10, confidence, factors, warnings, basis };
}
