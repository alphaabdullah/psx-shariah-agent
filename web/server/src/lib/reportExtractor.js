// Pulls key figures out of annual / quarterly report text. Every number keeps its page and source line,
// so the user can check it against the document before it is saved.
//
// No AI is involved. The method:
//   1. find the primary statements by their headings (profit or loss, financial position, cash flows)
//   2. on those pages read standard line items ("Profit before taxation", "Total assets", ...)
//   3. take the two numbers next to the label: this period and the previous period
//   4. work out the unit ("Rupees in thousand") so figures can be converted to plain rupees

const UNIT_MULTIPLIER = { thousand: 1e3, million: 1e6, billion: 1e9, crore: 1e7, rupees: 1 };
const UNIT_RE = /(?:rupees|rs\.?|pkr)\W{0,6}(?:in\W{0,3})?(thousand|million|billion|000|crore)/i;
const NUMBER_RE = /\(?-?\d[\d,]*(?:\.\d+)?\)?/g;

// metric -> which statement it lives on, a label, and regexes tried in priority order on the line start
export const METRICS = {
  revenue: {
    stmt: 'pl', label: 'Revenue / net sales',
    pats: [/^net\s+(?:sales|revenues?|turnover)\b/, /^(?:sales|revenues?|turnover)\s*[-–]\s*net\b/,
      /^revenues?\b(?!\s+reserve)/, /^turnover\b/, /^sales\b(?!\s*tax)/],
  },
  grossProfit: { stmt: 'pl', label: 'Gross profit', pats: [/^gross\s+(?:profit|\(?loss\)?)[\s/()a-z]*/] },
  financeCost: { stmt: 'pl', label: 'Finance cost', pats: [/^finance\s+costs?\b/] },
  profitBeforeTax: {
    stmt: 'pl', label: 'Profit before tax',
    pats: [/^(?:profit|loss|\(loss\)|\(loss\)\s*\/\s*profit|profit\s*\/\s*\(loss\)|profit\s*\/\s*loss)\s+before\s+(?:income\s+tax|taxation|tax)/],
  },
  profitAfterTax: {
    stmt: 'pl', label: 'Profit after tax',
    pats: [
      /^(?:net\s+)?(?:profit|loss|\(loss\)|\(loss\)\s*\/\s*profit|profit\s*\/\s*\(loss\))\s+(?:for\s+the\s+(?:year|period)|after\s+tax(?:ation)?)\b/,
      /^net\s+income\s+for\s+the\s+(?:year|period)\b/,
      /^net\s+(?:profit|income)\b/, /^profit\s+after\s+tax/,
    ],
    // "Net income from operating activities" is a cash-flow subtotal, not the year's profit.
    not: /\b(?:from|used\s+in|generated\s+from|provided\s+by)\s+(?:\(?used\)?\s+)?(?:operating|investing|financing)\s+activities/,
  },
  eps: {
    stmt: 'pl', label: 'Earnings per share', perShare: true,
    pats: [/^(?:basic\s+(?:and\s+diluted\s+)?)?(?:\(loss\)\s*\/\s*)?(?:earnings|profit)\s*(?:\/\s*\(loss\)\s*)?per\s+share/,
      /^\(?loss\)?\s+per\s+share/],
  },
  totalAssets: { stmt: 'bs', label: 'Total assets', pats: [/^total\s+assets\b/] },
  totalEquity: {
    stmt: 'bs', label: 'Total equity',
    pats: [/^total\s+(?:shareholders['’]?\s+)?equity\b(?!\s+and\s+liabilities)/, /^shareholders['’]?\s+equity\b/,
      /^total\s+equity\b(?!\s+and\s+liabilities)/,
      /^net\s+assets\b(?!\s+value)/, /^unit\s*holders?['’]?s?\s+fund\b/],
  },
  totalLiabilities: { stmt: 'bs', label: 'Total liabilities', pats: [/^total\s+liabilities\b(?!\s+and)/] },
  longTermBorrowings: {
    stmt: 'bs', label: 'Long-term borrowings',
    pats: [/^long[\s-]term\s+(?:financing|borrowings?|loans?|debt)\b/, /^term\s+finance/, /^non[\s-]current\s+borrowings?/],
  },
  shortTermBorrowings: {
    stmt: 'bs', label: 'Short-term borrowings',
    pats: [/^short[\s-]term\s+(?:borrowings?|financing|running\s+finance|loans?)\b/, /^running\s+finance/],
  },
  cash: {
    stmt: 'bs', label: 'Cash and bank balances',
    pats: [/^cash\s+and\s+(?:bank\s+balances|cash\s+equivalents|bank)\b/, /^cash\s+and\s+cash\s+equivalents/],
    // The cash flow statement opens with the balance at the START of the year. That is last
    // year's closing figure, not this year's, and taking it would be silently wrong.
    not: /\bat\s+(?:the\s+)?beginning\b/,
  },
  operatingCashFlow: {
    stmt: 'cf', label: 'Operating cash flow',
    pats: [/^net\s+cash[\w\s/()\-–,]*?operating\s+activities/],
  },
};
export const PER_SHARE_METRICS = new Set(['eps', 'dividendPerShare']);
export const METRIC_KEYS = [...Object.keys(METRICS), 'dividendPerShare'];

const STATEMENT_HEADINGS = {
  pl: ['statement of profit or loss', 'profit and loss account', 'income statement',
    'statement of comprehensive income', 'statement of profit and loss'],
  bs: ['statement of financial position', 'balance sheet', 'statement of assets and liabilities'],
  cf: ['statement of cash flows', 'cash flow statement'],
};
const DIVIDEND_RE = /(?:final\s+|interim\s+)?(?:cash\s+)?dividend[^.\n]{0,90}?(?:Rs\.?|PKR)\s*(\d+(?:\.\d+)?)\s*(?:\/-)?\s*(?:per\s+share|\/\s*share)/gi;

/** Convert a finding to its stored shape, adding plain-rupee values when the unit is known. */
export function withPkr(finding) {
  const perShare = Boolean(finding.perShare);
  const known = finding.unit != null && !perShare;
  const mult = UNIT_MULTIPLIER[finding.unit] ?? 1;
  return {
    ...finding,
    currentPkr: !known || finding.current == null ? null : finding.current * mult,
    priorPkr: !known || finding.prior == null ? null : finding.prior * mult,
  };
}

/** All numbers on a line. Drops a leading note reference, e.g. the 22 in "Net sales 22 195,310 160,000". */
export function numbersOnLine(line) {
  const tokens = line.match(NUMBER_RE) || [];
  const strip = (t) => t.replace(/^[()-]+|[()-]+$/g, '').replace(/,/g, '');
  let values = tokens.map((tok) => {
    const negative = tok.startsWith('(') || tok.startsWith('-');
    const value = Number(strip(tok));
    return negative ? -value : value;
  });
  if (tokens.length >= 3 && /^\d{1,2}$/.test(tokens[0].replace(/^\(|\)$/g, ''))) values = values.slice(1);
  return values.filter((v) => Number.isFinite(v));
}

function pageKind(text) {
  const head = text.slice(0, 700).toLowerCase();
  const kinds = new Set(Object.entries(STATEMENT_HEADINGS)
    .filter(([, heads]) => heads.some((h) => head.includes(h))).map(([k]) => k));
  const scope = head.includes('consolidated') && !head.includes('unconsolidated') ? 'consolidated' : 'standalone';
  return { kinds, scope };
}

function unitFor(pages, index) {
  for (const j of [index, index - 1, index + 1]) {
    if (j >= 0 && j < pages.length) {
      const m = pages[j].slice(0, 1200).match(UNIT_RE);
      if (m) {
        const u = m[1].toLowerCase();
        return u === '000' ? 'thousand' : u;
      }
    }
  }
  return null;
}

function compareKeys(a, b) {
  for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

/** Returns { findings, warnings }. `prefer` is 'standalone' or 'consolidated'. */
export function extractFindings(pages, prefer = 'standalone') {
  const warnings = [];
  const kinds = pages.map(pageKind);
  let wanted = prefer;
  if (!kinds.some((k) => k.scope === wanted && k.kinds.size)) {
    const other = wanted === 'standalone' ? 'consolidated' : 'standalone';
    if (kinds.some((k) => k.scope === other && k.kinds.size)) {
      warnings.push(`No ${wanted} statements found; using ${other} statements.`);
      wanted = other;
    }
  }

  const findings = [];
  for (const [metric, spec] of Object.entries(METRICS)) {
    let best = null; // { key: [offStatement, priority, pageIndex], finding }
    pages.forEach((text, idx) => {
      const { kinds: pageKinds, scope } = kinds[idx];
      const onStatement = pageKinds.has(spec.stmt);
      if (onStatement && scope !== wanted) return;
      for (const line of text.split('\n')) {
        const low = line.trim().toLowerCase().replace(/^[^a-z(]+/, '');
        const priority = spec.pats.findIndex((p) => p.test(low));
        if (priority === -1) continue;
        if (spec.not?.test(low)) continue;
        const nums = numbersOnLine(line);
        if (!nums.length) continue;
        const finding = {
          metric,
          label: spec.label,
          current: nums[0],
          prior: nums.length > 1 ? nums[1] : null,
          unit: spec.perShare ? null : unitFor(pages, idx),
          page: idx + 1,
          line: line.trim(),
          scope: onStatement ? scope : 'standalone',
          confidence: onStatement && priority === 0 ? 'high' : onStatement ? 'medium' : 'low',
          perShare: Boolean(spec.perShare),
        };
        const key = [onStatement ? 0 : 1, priority, idx];
        if (!best || compareKeys(key, best.key) < 0) best = { key, finding };
        // Keep looking down the page: an exact label often appears below a looser match.
      }
    });
    if (best) findings.push(withPkr(best.finding));
  }

  const allText = pages.join('\n');
  const dividends = [...allText.matchAll(DIVIDEND_RE)].map((m) => Number(m[1]));
  if (dividends.length) {
    DIVIDEND_RE.lastIndex = 0;
    const pageIndex = pages.findIndex((p) => new RegExp(DIVIDEND_RE.source, 'i').test(p));
    findings.push(withPkr({
      metric: 'dividendPerShare', label: 'Dividend per share (text mentions)', current: dividends[0], prior: null,
      unit: null, page: pageIndex >= 0 ? pageIndex + 1 : null,
      line: `${dividends.length} mention(s): ${dividends.slice(0, 5).map((d) => String(d)).join(', ')}`,
      scope: 'text', confidence: 'low', perShare: true,
    }));
  }

  const unitless = findings.filter((f) => f.unit == null && !f.perShare);
  if (unitless.length) {
    warnings.push(
      `No "Rupees in thousand" heading was found, so the unit is unset for: ${unitless.map((f) => f.label).join(', ')}. `
      + 'Check the heading above the figures in the report. If it shows full rupee amounts with no such heading, choose "rupees".',
    );
  }
  const found = new Set(findings.map((f) => f.metric));
  const missing = Object.entries(METRICS).filter(([m]) => !found.has(m)).map(([, s]) => s.label);
  if (missing.length) warnings.push(`Not found (enter manually if you need them): ${missing.join(', ')}`);
  return { findings, warnings };
}

/** Ratios from one document's metrics ({ metric: { current, prior, currentPkr, priorPkr } }). */
export function derive(metrics = {}) {
  const cur = (k) => metrics[k]?.currentPkr ?? null;
  const prior = (k) => metrics[k]?.priorPkr ?? null;
  const ratio = (a, b) => (a == null || !b ? null : a / b);
  const growth = (c, p) => (c == null || p == null || p === 0 ? null : ((c - p) / Math.abs(p)) * 100);
  const times100 = (v) => (v == null ? null : v * 100);

  const debts = [cur('longTermBorrowings'), cur('shortTermBorrowings')].filter((x) => x != null);
  const totalDebt = debts.length ? debts.reduce((a, b) => a + b, 0) : null;
  const pat = cur('profitAfterTax');
  const rev = cur('revenue');
  const pbt = cur('profitBeforeTax');
  const fin = cur('financeCost');
  return {
    netMarginPct: times100(ratio(pat, rev)),
    grossMarginPct: times100(ratio(cur('grossProfit'), rev)),
    roePct: times100(ratio(pat, cur('totalEquity'))),
    debtToEquity: ratio(totalDebt, cur('totalEquity')),
    debtToAssetsPct: times100(ratio(totalDebt, cur('totalAssets'))),
    interestCover: ratio(pbt == null || fin == null ? null : pbt + Math.abs(fin), fin ? Math.abs(fin) : null),
    revenueGrowthPct: growth(rev, prior('revenue')),
    profitGrowthPct: growth(pat, prior('profitAfterTax')),
    epsGrowthPct: growth(metrics.eps?.current ?? null, metrics.eps?.prior ?? null),
    eps: metrics.eps?.current ?? null,
    dividendPerShare: metrics.dividendPerShare?.current ?? null,
    operatingCashFlow: cur('operatingCashFlow'),
    profitAfterTax: pat,
  };
}
