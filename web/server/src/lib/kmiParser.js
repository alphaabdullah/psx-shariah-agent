// Reads the text of a PSX "Re-composition of KMI" notice and turns the big ratios table into records.
//
// How to read a table row in the notice (all on one line once the PDF text is rebuilt):
//   103 EFERT Engro Fertilizers Ltd * Compliant 5.62% 0.83% 0.96% 79.30% (98.51) 0.00 Compliant ★★★★
//   no  ticker name                 mark objective debt inv inc illiquid netLiquid price FINAL STATUS rating
//
// Rules this parser follows:
// - The "Final Shariah Status" (the last Compliant / Non-Compliant) is PSX's official verdict. It already
//   includes PSX's documented exceptions, so it is stored as `status` and wins over any recalculation.
// - A company listed with no ratios and a bare "Compliant" means "no recent financials, no Shariah opinion".
//   That is NOT compliant, so it is stored as "No opinion".

const PCT = String.raw`(?:N/A|\d[\d,]*(?:\.\d+)?%)`;
const NLA = String.raw`(?:N/A|\(\d[\d,]*(?:\.\d+)?\)|-?\d[\d,]*(?:\.\d+)?)`;
const PRICE = String.raw`(?:N/A|\d[\d,]*(?:\.\d+)?)`;
const TICKER = String.raw`[A-Z0-9][A-Z0-9&\-]{0,11}`;

const ROW_FULL = new RegExp(
  String.raw`^(?<no>\d{1,4})\s+(?<ticker>${TICKER})\s+(?<name>.+?)\s+` +
    String.raw`(?<obj>Non-Compliant|Compliant)\s+` +
    String.raw`(?<debt>${PCT})\s+(?<inv>${PCT})\s+(?<inc>${PCT})\s+(?<ill>${PCT})\s+` +
    String.raw`(?<nla>${NLA})\s+(?<price>${PRICE})` +
    String.raw`(?:\s+(?<final>Non-Compliant|Compliant))?(?<tail>.*)$`,
);
const ROW_SHORT = new RegExp(
  String.raw`^(?<no>\d{1,4})\s+(?<ticker>${TICKER})\s+(?<name>.+?)\s+` +
    String.raw`(?<obj>Non-Compliant|Compliant)\s*(?<tail>.*)$`,
);
const ROW_START = new RegExp(String.raw`^\d{1,4}\s+${TICKER}\s+\S`);
const MEMBER_LINE = new RegExp(String.raw`^\d{1,2}\s+(?<ticker>[A-Z][A-Z0-9&\-]{1,11})\s+(?<name>.+)$`);
const MARKS = /(?:^|\s)((?:\*{1,2}|\^{1,3}|#{1,2})(?:\s*(?:\*{1,2}|\^{1,3}|#{1,2}))*)(?=\s|$)/g;
const SKIP_PREFIXES = ['No. Ticker', 'NOTICE', 'Strategy,', 'RECOMPOSITION', '(COMPLETE', 'Disclaimer', 'Sr.', 'Ratings'];

const pct = (token) => (!token || token === 'N/A' ? null : Number(token.replace('%', '').replace(/,/g, '')));

function num(token) {
  if (!token || token === 'N/A') return null;
  const negative = token.startsWith('(') || token.startsWith('-');
  const value = Number(token.replace(/[()-]/g, '').replace(/,/g, ''));
  return negative ? -value : value;
}

function cleanName(raw) {
  const marks = [];
  const name = raw.replace(MARKS, (_all, group) => {
    marks.push(...group.split(/\s+/).filter(Boolean));
    return ' ';
  });
  return { name: name.replace(/\s+/g, ' ').replace(/^[ ,]+|[ ,]+$/g, ''), marks };
}

function tailInfo(tail = '') {
  const stars = (tail.match(/★/g) || []).length;
  const note = tail.replace(/★/g, ' ').match(/(?<![\d.])([123])(?![\d.%])/);
  let label = null;
  if (stars === 0) {
    if (/\bNR\b/.test(tail)) label = 'NR';
    else if (tail.includes('N/A')) label = 'N/A';
  }
  return {
    ratingStars: stars || null,
    ratingLabel: label,
    accountsNote: note ? Number(note[1]) : null,
    ncByNature: tail.toLowerCase().includes('nc by nature'),
  };
}

function kindOf(ticker, name, marks) {
  const low = name.toLowerCase();
  if (ticker.endsWith('ETF') || low.split(/\s+/).includes('etf') || low.includes('exchange traded')) return 'ETF';
  if (low.includes('reit')) return 'REIT';
  if (marks.includes('**')) return 'Islamic financial institution';
  return 'Company';
}

function makeRecord(match, page, full) {
  const g = match.groups;
  const { name, marks } = cleanName(g.name);
  const kind = kindOf(g.ticker, name, marks);
  const rec = {
    ticker: g.ticker,
    name,
    kind,
    objective: g.obj,
    debtToAssetsPct: null,
    nonCompliantInvestmentsPct: null,
    nonCompliantIncomePct: null,
    illiquidAssetsPct: null,
    netLiquidAssetsPerShare: null,
    sharePrice: null,
    marks,
    provisionalPurification: marks.includes('*'),
    hasExceptionNote: marks.some((m) => m.startsWith('^') || m.startsWith('#')),
    page,
    ...tailInfo(g.tail),
  };
  if (full) {
    rec.debtToAssetsPct = pct(g.debt);
    rec.nonCompliantInvestmentsPct = pct(g.inv);
    rec.nonCompliantIncomePct = pct(g.inc);
    rec.illiquidAssetsPct = pct(g.ill);
    rec.netLiquidAssetsPerShare = num(g.nla);
    rec.sharePrice = num(g.price);
    if (g.final) rec.status = g.final;
    else rec.status = g.obj === 'Non-Compliant' ? 'Non-Compliant' : 'Unknown';
  } else if (g.obj === 'Non-Compliant') {
    rec.status = 'Non-Compliant';
  } else {
    // A bare "Compliant": ETFs state their status; for a company it only means the business activity
    // passed and there were no financials to screen.
    rec.status = kind === 'ETF' ? 'Compliant' : 'No opinion';
  }
  return rec;
}

/** Rejoin table rows whose company name wrapped onto the next line(s). */
function joinWrappedLines(lines) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i].trim();
    if (ROW_START.test(line) && !line.includes('Compliant')) {
      let joined = line;
      let j = i + 1;
      while (j < lines.length && j - i <= 3 && !ROW_START.test(lines[j].trim())) {
        joined += ` ${lines[j].trim()}`;
        j += 1;
        if (joined.includes('Compliant')) break;
      }
      if (joined.includes('Compliant')) {
        out.push(joined);
        i = j;
        continue;
      }
    }
    out.push(line);
    i += 1;
  }
  return out;
}

function readMeta(raw) {
  // Collapse line breaks first: in real notices a sentence such as "shall take effect from
  // Tuesday, December 01, 2026" is split across two lines, which would hide the date.
  const text = raw.replace(/\s+/g, ' ');
  const meta = {};
  let m = text.match(/PSX\/N-?\s*(\d+)/);
  if (m) meta.noticeNo = `PSX/N-${m[1]}`;
  m = text.match(/effect from\s+(?:\w+day,?\s+)?(\w+ \d{1,2}, \d{4})/i);
  if (m) meta.effective = m[1];
  m = text.match(/(?:accounts (?:as of|for the period ended)|period ended)\s+(\w+ ?\d{0,2},? ?\d{4})/i);
  if (m) meta.accountsPeriod = m[1].trim();
  m = text.match(/\(D\/A\s*<\s*(\d+)%\)/);
  if (m) meta.debtLimitPct = Number(m[1]);
  m = text.match(/shall comprise\s+(\d+)\s+constituent/i);
  if (m) meta.statedConstituents = Number(m[1]);
  m = text.match(/Share Price as\s*of\s*(\w+ \d{1,2},\s*\d{4})/i);
  if (m) meta.priceDate = m[1];
  meta.kind = /kmi[\s-]*all[\s-]*share/i.test(text) ? 'KMI All Share' : 'KMI-30';
  return meta;
}

/** Main entry: `pages` is an array of page texts. Returns { meta, rows, kmi30 }. */
export function parseKmiPages(pages) {
  const rows = new Map();
  const kmi30 = [];

  const NAME_TAIL = /^(?:Limited|Ltd\.?|Company|Corporation|Industries|Mills|Modaraba|Fund|Trust|Pakistan|\(Pakistan\)|Pvt\.?)(?:\s+(?:Limited|Ltd\.?))?$/i;

  pages.forEach((text, index) => {
    const page = index + 1;
    let lastRecord = null;
    const lines = joinWrappedLines(text.split('\n'));
    const isMemberList = text.toLowerCase().includes('list of companies included in the kmi');
    for (const line of lines) {
      if (!line || SKIP_PREFIXES.some((p) => line.startsWith(p))) continue;
      // A company name can wrap so that its last word sits on a line below the numbers.
      if (lastRecord && NAME_TAIL.test(line)) {
        lastRecord.name = `${lastRecord.name} ${line}`;
        lastRecord = null;
        continue;
      }
      lastRecord = null; // the wrapped-name check only applies to the very next line
      if (isMemberList && !line.includes('Compliant')) {
        const member = line.match(MEMBER_LINE);
        if (member) kmi30.push(member.groups.ticker);
        continue;
      }
      let record;
      const full = line.match(ROW_FULL);
      if (full) {
        record = makeRecord(full, page, true);
      } else {
        const short = line.match(ROW_SHORT);
        if (!short || /\d+(?:\.\d+)?%/.test(line)) continue;
        record = makeRecord(short, page, false);
      }
      lastRecord = record;
      const previous = rows.get(record.ticker);
      // keep the first full-ratio record per ticker; a later bare row never overwrites a real verdict
      if (!previous || (previous.status === 'No opinion' && record.status !== 'No opinion')) {
        rows.set(record.ticker, record);
      }
    }
  });

  const list = [...rows.values()];
  const meta = readMeta(pages.join('\n'));
  meta.rows = list.length;
  meta.compliant = list.filter((r) => r.status === 'Compliant').length;
  meta.nonCompliant = list.filter((r) => r.status === 'Non-Compliant').length;
  meta.noOpinion = list.filter((r) => r.status === 'No opinion').length;
  return { meta, rows: list, kmi30 };
}

export function lookup(table, ticker) {
  if (!table) return null;
  const t = String(ticker).toUpperCase().trim();
  return (table.rows || []).find((r) => r.ticker === t) || null;
}

/** Notice numbers like "PSX/N-1483" grow over time; used to warn when an older notice is imported. */
export function noticeNumber(meta) {
  const m = String(meta?.noticeNo || '').match(/(\d+)$/);
  return m ? Number(m[1]) : null;
}
