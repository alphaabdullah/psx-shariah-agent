// Arithmetic checks on a set of extracted figures.
//
// These exist because OCR misreads digits and sometimes drops a number entirely. A wrong figure
// looks perfectly normal on its own; it only gives itself away when it contradicts another figure.
// So we check the relationships that must hold in any set of accounts, and say plainly what does
// not add up. Nothing here blocks a save: the person decides. It only makes a problem visible.
//
// A check is skipped when the figures it needs are missing. Silence means "nothing contradicted",
// never "everything is correct".

const LABELS = {
  revenue: 'Revenue',
  grossProfit: 'Gross profit',
  profitBeforeTax: 'Profit before tax',
  profitAfterTax: 'Profit after tax',
  totalAssets: 'Total assets',
  totalEquity: 'Total equity',
  totalLiabilities: 'Total liabilities',
  eps: 'Earnings per share',
  financeCost: 'Finance cost',
};

const money = (n) => (n == null ? '–' : n.toLocaleString('en-US', { maximumFractionDigits: 0 }));

/** Reads either {metric: {current, prior}} or the richer saved shape with PKR values. */
function value(figures, metric, which = 'current') {
  const f = figures?.[metric];
  if (f == null) return null;
  const raw = which === 'current' ? (f.currentPkr ?? f.current) : (f.priorPkr ?? f.prior);
  return typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
}

/**
 * @returns {Array<{level: 'error'|'warning', title: string, detail: string}>}
 */
export function runChecks(figures) {
  const problems = [];
  const both = (metric) => [value(figures, metric), value(figures, metric, 'prior')];

  // 1. The balance sheet must balance. This is the strongest check there is: three figures read
  //    independently, which cannot agree by accident if one of them was misread.
  const assets = value(figures, 'totalAssets');
  const equity = value(figures, 'totalEquity');
  const liabilities = value(figures, 'totalLiabilities');
  if (assets && equity != null && liabilities != null) {
    const gap = assets - (equity + liabilities);
    if (Math.abs(gap) / Math.abs(assets) > 0.01) {
      problems.push({
        level: 'error',
        title: 'The balance sheet does not balance',
        detail: `Total assets ${money(assets)} should equal equity ${money(equity)} plus liabilities `
          + `${money(liabilities)} = ${money(equity + liabilities)}. It is out by ${money(gap)}. `
          + 'One of those three figures has been misread.',
      });
    }
  }

  // 2. Tax reduces profit, so profit after tax cannot exceed profit before tax by much.
  //    (A deferred tax credit can reverse this, so a small excess is only worth a warning.)
  const pbt = value(figures, 'profitBeforeTax');
  const pat = value(figures, 'profitAfterTax');
  if (pbt != null && pat != null && pbt > 0 && pat > pbt * 1.02) {
    problems.push({
      level: 'warning',
      title: 'Profit after tax is higher than profit before tax',
      detail: `${money(pat)} after tax against ${money(pbt)} before tax. This happens with a tax `
        + 'credit, but it usually means a digit was misread.',
    });
  }

  // 3. Gross profit is what is left of revenue, so it cannot be larger than revenue.
  const revenue = value(figures, 'revenue');
  const gross = value(figures, 'grossProfit');
  if (revenue != null && gross != null && revenue > 0 && gross > revenue) {
    problems.push({
      level: 'error',
      title: 'Gross profit is larger than revenue',
      detail: `Gross profit ${money(gross)} against revenue ${money(revenue)}. One of the two is wrong, `
        + 'or a figure was taken from the wrong column.',
    });
  }

  // 4. A figure found for one year only, when most others have both. This is the error that costs
  //    the most: the single number is usually last year's, and gets taken for this year's.
  const withBoth = [];
  const currentOnly = [];
  for (const metric of Object.keys(LABELS)) {
    const [now, before] = both(metric);
    if (now != null && before != null) withBoth.push(metric);
    else if (now != null) currentOnly.push(metric);
  }
  if (withBoth.length >= 3 && currentOnly.length) {
    for (const metric of currentOnly) {
      problems.push({
        level: 'warning',
        title: `Only one figure found for ${LABELS[metric]}`,
        detail: `Every other line has both years, so a number may have been missed. Check on the page `
          + `whether ${money(value(figures, metric))} is this year or last year.`,
      });
    }
  }

  // 5. A figure that moved by more than tenfold. Real businesses sometimes do this; misread digits
  //    do it far more often.
  for (const metric of ['revenue', 'profitAfterTax', 'totalAssets', 'totalEquity']) {
    const [now, before] = both(metric);
    if (now && before && Math.abs(before) > 0) {
      const ratio = Math.abs(now) / Math.abs(before);
      if (ratio > 10 || ratio < 0.1) {
        problems.push({
          level: 'warning',
          title: `${LABELS[metric]} changed more than tenfold`,
          detail: `${money(before)} to ${money(now)}. Worth a look: a dropped comma or an extra digit `
            + 'produces exactly this.',
        });
      }
    }
  }

  // 6. Equity larger than assets means liabilities are negative, which cannot happen.
  if (assets != null && equity != null && assets > 0 && equity > assets * 1.01) {
    problems.push({
      level: 'error',
      title: 'Equity is larger than total assets',
      detail: `Equity ${money(equity)} against assets ${money(assets)}. That would mean negative `
        + 'liabilities, so one figure is wrong.',
    });
  }

  return problems;
}

/** True when nothing contradicted. Not a guarantee that the figures are right. */
export const checksPassed = (problems) => problems.every((p) => p.level !== 'error');

/**
 * Which figures are proven correct by agreeing with other figures.
 *
 * A single number can be misread without anything looking wrong. A number that takes part in an
 * identity which holds exactly cannot be, short of two errors cancelling out. Those figures need
 * no human review, which is the whole point: it leaves you only the genuinely uncertain ones.
 *
 * Only identities strong enough to be proof count here. "Gross profit is less than revenue" is
 * true of almost any pair of numbers, so it proves nothing and is left out.
 *
 * @returns {Set<string>} metric names proven by at least one identity that holds
 */
export function provenFigures(figures) {
  const proven = new Set();
  const v = (metric, which) => value(figures, metric, which);

  // Assets = equity + liabilities, for either year. Three numbers read separately cannot agree
  // to within a rounding error by chance.
  for (const which of ['current', 'prior']) {
    const assets = v('totalAssets', which);
    const equity = v('totalEquity', which);
    const liabilities = v('totalLiabilities', which);
    if (assets && equity != null && liabilities != null) {
      if (Math.abs(assets - (equity + liabilities)) / Math.abs(assets) <= 0.005) {
        proven.add('totalAssets').add('totalEquity').add('totalLiabilities');
      }
    }
  }
  return proven;
}

/** Confirmation levels, strongest first. The agent trusts everything except "unchecked". */
export const CONFIRMATION = {
  CROSS_CHECKED: 'cross-checked',   // proven by arithmetic against other figures
  EXACT_MATCH: 'exact-match',       // read from a text PDF, so no OCR could misread it
  REVIEWED: 'reviewed',             // you looked at it and agreed
  UNCHECKED: 'unchecked',           // saved without being looked at
};

export const TRUSTED_CONFIRMATIONS = new Set([
  CONFIRMATION.CROSS_CHECKED, CONFIRMATION.EXACT_MATCH, CONFIRMATION.REVIEWED,
]);

/**
 * Work out, for each figure, whether it still needs your eyes.
 * Mutates nothing: returns a new list with `confirmation` and `needsReview` set.
 */
export function classifyFindings(findings, { fromOcr = false } = {}) {
  const proven = provenFigures(Object.fromEntries(findings.map((f) => [f.metric, f])));
  return findings.map((finding) => {
    let confirmation = CONFIRMATION.UNCHECKED;
    if (proven.has(finding.metric)) {
      confirmation = CONFIRMATION.CROSS_CHECKED;
    } else if (!fromOcr && finding.confidence === 'high') {
      // Straight from a text PDF, matched on an exact label on the right statement page.
      confirmation = CONFIRMATION.EXACT_MATCH;
    }
    return {
      ...finding,
      confirmation,
      needsReview: confirmation === CONFIRMATION.UNCHECKED,
    };
  });
}
