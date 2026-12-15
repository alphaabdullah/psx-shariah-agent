import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { extractPages, hasReadableText, readableTextProblem, splitPastedText, fragmentsToLines } from '../src/lib/pdfText.js';
import { parseKmiPages, lookup } from '../src/lib/kmiParser.js';
import { extractFindings, derive, numbersOnLine } from '../src/lib/reportExtractor.js';
import { evaluate } from '../src/lib/verdict.js';
import { buildMetrics, addDocument, emptyDossier, setPosition, removeDocument, safeTicker, pickLatest, confirmationSummary } from '../src/lib/dossier.js';
import { createMemoryStore } from '../src/store/memoryStore.js';
import { createFileStore } from '../src/store/fileStore.js';
import { runChecks, provenFigures, classifyFindings, CONFIRMATION } from '../src/lib/checks.js';
import { parsePageSpec } from '../src/lib/ocr.js';

const fx = (n) => fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures', n));

test('fragmentsToLines groups by height and orders left to right', () => {
  const frag = (str, x, y) => ({ str, transform: [1, 0, 0, 1, x, y], width: str.length * 5 });
  const lines = fragmentsToLines([frag('B', 100, 700), frag('A', 10, 701), frag('next', 10, 650)]);
  assert.deepEqual(lines, ['A B', 'next']);
});

test('pasted text and readability', () => {
  assert.deepEqual(splitPastedText('a\fb'), ['a', 'b']);
  assert.equal(hasReadableText(['x']), false);
  assert.equal(hasReadableText(['x'.repeat(300)]), true);
});

test('a scanned report is recognised, even when one page carries typed text', async () => {
  const scanned = await extractPages(fx('scanned_report.pdf'));
  assert.equal(scanned.length, 8);
  const problem = readableTextProblem(scanned);
  assert.match(problem, /1 of 8 pages/);
  assert.match(problem, /scanned/i);
  // A genuine text report must not be rejected.
  assert.equal(readableTextProblem(await extractPages(fx('annual_report.pdf'))), null);
  // Nothing at all on any page.
  assert.match(readableTextProblem(['', '']), /No readable text/);
  // A short pasted extract is still fine: the page rule only applies to multi-page documents.
  assert.equal(readableTextProblem(['Profit after tax 1,000 900. ' + 'x'.repeat(300)]), null);
});

test('KMI notice: real PDF round trip', async () => {
  const table = parseKmiPages(await extractPages(fx('kmi_notice.pdf')));
  assert.equal(table.meta.noticeNo, 'PSX/N-1483');
  assert.equal(table.meta.debtLimitPct, 33);
  assert.equal(table.meta.effective, 'December 1, 2026'); // date split across two lines must still be found
  assert.equal(table.meta.kind, 'KMI All Share');
  assert.equal(table.rows.length, 6);
  const e = lookup(table, 'efert');
  assert.equal(e.status, 'Compliant');
  assert.equal(e.debtToAssetsPct, 5.62);
  assert.equal(e.netLiquidAssetsPerShare, -98.51);
  assert.equal(e.nonCompliantIncomePct, 0.96);
  assert.equal(lookup(table, 'MEBL').kind, 'Islamic financial institution');
  assert.equal(lookup(table, 'HUBC').provisionalPurification, true);
  assert.equal(lookup(table, 'CONV').status, 'Non-Compliant');
  assert.equal(lookup(table, 'NOFIN').status, 'No opinion'); // bare "Compliant" is not an opinion
  const wrap = lookup(table, 'WRAP');
  assert.equal(wrap.status, 'Compliant');
  assert.equal(wrap.name, 'Very Long Company Name Of Pakistan Limited');
  assert.equal(lookup(table, 'ZZZZ'), null);
});

test('annual report: figures, units, note refs, standalone over consolidated', async () => {
  const pages = await extractPages(fx('annual_report.pdf'));
  const { findings } = extractFindings(pages, 'standalone');
  const get = (m) => findings.find((f) => f.metric === m);
  assert.equal(get('revenue').current, 195310); // note ref "22" dropped
  assert.equal(get('revenue').currentPkr, 195310 * 1000);
  assert.equal(get('profitAfterTax').current, 35000);
  assert.equal(get('financeCost').current, -5000);
  assert.equal(get('eps').current, 10.5);
  assert.equal(get('dividendPerShare').current, 5.5);
  const cons = extractFindings(pages, 'consolidated').findings.find((f) => f.metric === 'profitAfterTax');
  assert.equal(cons.current, 77000);
  assert.equal(cons.scope, 'consolidated');
});

test('numbersOnLine', () => {
  assert.deepEqual(numbersOnLine('Net sales 22 195,310 160,000'), [195310, 160000]);
  assert.deepEqual(numbersOnLine('Finance cost (5,000) (6,000)'), [-5000, -6000]);
});

const annualItems = [
  { metric: 'revenue', current: 200, prior: 160, unit: 'million' },
  { metric: 'profitAfterTax', current: 40, prior: 28, unit: 'million' },
  { metric: 'profitBeforeTax', current: 50, prior: 40, unit: 'million' },
  { metric: 'financeCost', current: 2, prior: 3, unit: 'million' },
  { metric: 'totalEquity', current: 300, prior: 260, unit: 'million' },
  { metric: 'totalAssets', current: 500, prior: 450, unit: 'million' },
  { metric: 'longTermBorrowings', current: 30, prior: 40, unit: 'million' },
  { metric: 'operatingCashFlow', current: 60, prior: 50, unit: 'million' },
  { metric: 'eps', current: 10, prior: 7 },
  { metric: 'dividendPerShare', current: 3 },
];
const mkDoc = (items, kind = 'annual', period = 'FY2025') => {
  const { metrics, problems } = buildMetrics(items);
  assert.deepEqual(problems, []);
  return addDocument(emptyDossier('EFERT'), { kind, period, metrics }).doc;
};
const kmiOk = { status: 'Compliant', nonCompliantIncomePct: 1.5, ratingStars: 4 };

test('buildMetrics recomputes PKR from the unit and rejects a missing unit', () => {
  const { metrics } = buildMetrics([{ metric: 'revenue', current: 5, prior: 4, unit: 'million', currentPkr: 1 }]);
  assert.equal(metrics.revenue.currentPkr, 5e6);
  assert.match(buildMetrics([{ metric: 'revenue', current: 5 }]).problems[0], /unit/i);
  assert.equal(buildMetrics([{ metric: 'bogus', current: 5, unit: 'million' }]).metrics.bogus, undefined);
});

test('derive ratios', () => {
  const r = derive(mkDoc(annualItems).metrics);
  assert.ok(Math.abs(r.profitGrowthPct - (12 / 28) * 100) < 1e-6);
  assert.ok(Math.abs(r.debtToEquity - 0.1) < 1e-9);
  assert.ok(Math.abs(r.interestCover - 26) < 1e-9);
});

test('verdict: strong company, not owned -> BUY; owned -> HOLD; purification warning', () => {
  const annual = mkDoc(annualItems);
  const buy = evaluate({ annual, kmiRow: kmiOk, price: 70, position: null });
  assert.equal(buy.action, 'BUY');
  assert.ok(buy.warnings.some((w) => /Purify/.test(w)));
  const held = evaluate({ annual, kmiRow: kmiOk, price: 70, position: { shares: 100, avgPrice: 50 } });
  assert.equal(held.action, 'HOLD');
});

test('verdict: Shariah gate overrides strong numbers', () => {
  const annual = mkDoc(annualItems);
  const bad = { status: 'Non-Compliant' };
  assert.equal(evaluate({ annual, kmiRow: bad, price: 70, position: { shares: 10 } }).action, 'SELL');
  assert.equal(evaluate({ annual, kmiRow: bad, price: 70, position: null }).action, 'AVOID');
  assert.equal(evaluate({ annual, kmiRow: null, price: 70, position: null }).action, 'WAIT');
  assert.equal(evaluate({ annual, kmiRow: { status: 'No opinion' }, price: 70, position: null }).action, 'WAIT');
});

test('verdict: weak company owned -> SELL; too little data -> WAIT', () => {
  const weak = mkDoc([
    { metric: 'profitAfterTax', current: -20, prior: 10, unit: 'million' },
    { metric: 'revenue', current: 80, prior: 100, unit: 'million' },
    { metric: 'totalEquity', current: 100, prior: 100, unit: 'million' },
    { metric: 'longTermBorrowings', current: 300, prior: 200, unit: 'million' },
    { metric: 'operatingCashFlow', current: -5, prior: 5, unit: 'million' },
  ]);
  assert.equal(evaluate({ annual: weak, kmiRow: kmiOk, price: 50, position: { shares: 10 } }).action, 'SELL');
  const thin = mkDoc([{ metric: 'revenue', current: 80, prior: 100, unit: 'million' }]);
  assert.equal(evaluate({ annual: thin, kmiRow: kmiOk, price: 50, position: null }).action, 'WAIT');
  assert.equal(evaluate({ annual: null, kmiRow: kmiOk, price: 50, position: null }).action, 'WAIT');
});

test('dossier helpers: same period replaces, latest wins, position, ticker safety', () => {
  let d = emptyDossier('ABC');
  d = addDocument(d, { kind: 'annual', period: 'FY2024', metrics: {} }).dossier;
  d = addDocument(d, { kind: 'annual', period: 'FY2025', metrics: {} }).dossier;
  d = addDocument(d, { kind: 'annual', period: 'FY2025', metrics: {} }).dossier;
  assert.equal(d.documents.length, 2);
  assert.equal(pickLatest(d.documents, 'annual').period, 'FY2025');
  assert.equal(removeDocument(d, d.documents[0].id).documents.length, 1);
  assert.equal(setPosition(d, '100', '55.5').position.shares, 100);
  assert.equal(safeTicker('efert '), 'EFERT');
  assert.equal(safeTicker('../etc'), null);
});

test('memory store keeps independent copies', async () => {
  const s = createMemoryStore();
  assert.equal(await s.getKmi(), null);
  const d = emptyDossier('ABC');
  await s.saveDossier(d);
  d.documents.push('mutated');
  assert.equal((await s.getDossier('ABC')).documents.length, 0);
  assert.equal((await s.listDossiers()).length, 1);
});


test('file store: data survives a restart, and a second store reads what the first wrote', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'psx-data-'));
  try {
    const first = createFileStore(dir);
    assert.equal(await first.getKmi(), null);       // nothing saved yet
    assert.deepEqual(await first.listDossiers(), []); // no folder yet, must not throw

    await first.saveKmi({ meta: { noticeNo: 'PSX/N-1483' }, rows: [{ ticker: 'EFERT', status: 'Compliant' }] });
    await first.saveDossier({ ticker: 'EFERT', documents: [], position: { shares: 250, avgPrice: 180 } });
    await first.saveDossier({ ticker: 'ABOT', documents: [], position: { shares: 0, avgPrice: null } });

    // A brand new store object, as if the server had been stopped and started again.
    const second = createFileStore(dir);
    const kmi = await second.getKmi();
    assert.equal(kmi.meta.noticeNo, 'PSX/N-1483');
    assert.equal(kmi.rows[0].ticker, 'EFERT');
    assert.ok(kmi.savedAt, 'the save time is recorded');
    assert.equal((await second.getDossier('EFERT')).position.shares, 250);
    assert.equal(await second.getDossier('NOSUCH'), null);
    assert.deepEqual((await second.listDossiers()).map((d) => d.ticker), ['ABOT', 'EFERT']);

    // No leftover temporary files after a save.
    assert.deepEqual(fs.readdirSync(dir).filter((n) => n.endsWith('.tmp')), []);

    // A damaged file is reported clearly instead of crashing the server.
    fs.writeFileSync(path.join(dir, 'kmi.json'), '{ not json');
    await assert.rejects(() => second.getKmi(), /damaged/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});


test('page specs', () => {
  assert.deepEqual(parsePageSpec('9-12'), [9, 10, 11, 12]);
  assert.deepEqual(parsePageSpec('9,11, 9'), [9, 11]);
  assert.deepEqual(parsePageSpec('5-8', 6), [5, 6]);          // beyond the end of the file
  assert.deepEqual(parsePageSpec('rubbish'), []);
  assert.equal(parsePageSpec('1-9999').length, 200);           // guarded against a silly range
});

test('arithmetic checks catch what OCR gets wrong', () => {
  const clean = {
    revenue: { current: 200, prior: 160 }, grossProfit: { current: 60, prior: 50 },
    profitBeforeTax: { current: 50, prior: 40 }, profitAfterTax: { current: 35, prior: 28 },
    totalAssets: { current: 500, prior: 450 }, totalEquity: { current: 300, prior: 260 },
    totalLiabilities: { current: 200, prior: 190 },
  };
  assert.deepEqual(runChecks(clean), []);

  const unbalanced = runChecks({ ...clean, totalLiabilities: { current: 150, prior: 190 } });
  assert.equal(unbalanced[0].level, 'error');
  assert.match(unbalanced[0].title, /does not balance/);

  const grossTooBig = runChecks({ ...clean, grossProfit: { current: 600, prior: 50 } });
  assert.ok(grossTooBig.some((p) => p.level === 'error' && /Gross profit is larger/.test(p.title)));

  const taxed = runChecks({ ...clean, profitAfterTax: { current: 80, prior: 28 } });
  assert.ok(taxed.some((p) => /higher than profit before tax/.test(p.title)));

  // The MIIETF failure: one year's figure dropped, leaving a single number that looks current.
  const dropped = runChecks({ ...clean, eps: { current: 6030717 } });
  assert.ok(dropped.some((p) => p.level === 'warning' && /Only one figure found/.test(p.title)));

  // A misread digit that multiplies a figure tenfold.
  const jumped = runChecks({ ...clean, revenue: { current: 2000, prior: 160 } });
  assert.ok(jumped.some((p) => /more than tenfold/.test(p.title)));

  // Checks stay quiet when the figures they need are absent.
  assert.deepEqual(runChecks({ revenue: { current: 200, prior: 160 } }), []);
});


test('extractor does not mistake cash-flow lines for the year\'s profit', () => {
  const page = [
    'INCOME STATEMENT',
    'Net income from operating activities during the year 264,439,596 65,848,584',
    'Net income for the year after taxation 532,408,415 104,092,696',
  ].join('\n');
  const { findings } = extractFindings([page]);
  const pat = findings.find((f) => f.metric === 'profitAfterTax');
  assert.equal(pat.current, 532408415, 'must take the year\'s profit, not the operating subtotal');
});

test('extractor takes closing cash, not the opening balance', () => {
  const page = [
    'STATEMENT OF CASH FLOWS',
    'Cash and cash equivalents at beginning of the year 10,324,880 1,948,587',
    'Cash and cash equivalents at the end of the year 5 96,227,406 10,324,880',
  ].join('\n');
  const cash = extractFindings([page]).findings.find((f) => f.metric === 'cash');
  assert.equal(cash.current, 96227406);
});

test('extractor copes with fund wording and OCR specks at the start of a line', () => {
  const page = [
    'STATEMENT OF ASSETS AND LIABILITIES',
    'TOTAL ASSETS 2,079,437,052 355,249,601',
    ', TOTAL LIABILITIES 94,375,802 9,660,481',   // the comma is OCR noise
    'NET ASSETS 1,985,061,250 345,589,120',       // a fund\'s word for equity
    'NET ASSET VALUE PER UNIT 17.23 13.36',
  ].join('\n');
  const { findings } = extractFindings([page]);
  const get = (m) => findings.find((f) => f.metric === m);
  assert.equal(get('totalAssets').current, 2079437052);
  assert.equal(get('totalLiabilities').current, 94375802);
  assert.equal(get('totalEquity').current, 1985061250, 'net assets, not net asset value per unit');
});


test('figures that prove each other need no review; the rest do', () => {
  // The real MIIETF numbers: assets = equity + liabilities exactly.
  const findings = [
    { metric: 'totalAssets', current: 2079437052, currentPkr: 2079437052, confidence: 'low' },
    { metric: 'totalEquity', current: 1985061250, currentPkr: 1985061250, confidence: 'low' },
    { metric: 'totalLiabilities', current: 94375802, currentPkr: 94375802, confidence: 'low' },
    { metric: 'profitAfterTax', current: 532408415, currentPkr: 532408415, confidence: 'low' },
  ];
  assert.deepEqual([...provenFigures(Object.fromEntries(findings.map((f) => [f.metric, f])))].sort(),
    ['totalAssets', 'totalEquity', 'totalLiabilities']);

  const classified = classifyFindings(findings, { fromOcr: true });
  const by = Object.fromEntries(classified.map((f) => [f.metric, f]));
  assert.equal(by.totalAssets.confirmation, CONFIRMATION.CROSS_CHECKED);
  assert.equal(by.totalAssets.needsReview, false);
  assert.equal(by.profitAfterTax.confirmation, CONFIRMATION.UNCHECKED);
  assert.equal(by.profitAfterTax.needsReview, true);

  // A balance sheet that does not balance proves nothing.
  const wrong = classifyFindings(findings.map((f) => (
    f.metric === 'totalLiabilities' ? { ...f, current: 1, currentPkr: 1 } : f
  )), { fromOcr: true });
  assert.ok(wrong.every((f) => f.needsReview), 'nothing is proven when the identity fails');
});

test('a text PDF read on an exact label needs no review; OCR always does', () => {
  const finding = [{ metric: 'revenue', current: 195310, currentPkr: 195310000, confidence: 'high' }];
  assert.equal(classifyFindings(finding, { fromOcr: false })[0].confirmation, CONFIRMATION.EXACT_MATCH);
  assert.equal(classifyFindings(finding, { fromOcr: false })[0].needsReview, false);
  assert.equal(classifyFindings(finding, { fromOcr: true })[0].needsReview, true);
});

test('the server decides what counts as proven, not the browser', () => {
  const items = [
    { metric: 'totalAssets', current: 500, unit: 'million', keep: true },
    { metric: 'totalEquity', current: 300, unit: 'million', keep: true },
    { metric: 'totalLiabilities', current: 200, unit: 'million', keep: true },
    // the page claims these are proven; nothing proves them, so they must be downgraded
    { metric: 'cash', current: 25, unit: 'million', keep: true, confirmation: 'cross-checked' },
    { metric: 'operatingCashFlow', current: 48, unit: 'million', keep: true, confirmation: 'exact-match' },
    { metric: 'profitAfterTax', current: 35, unit: 'million', keep: true, confirmation: 'reviewed' },
  ];
  const { metrics } = buildMetrics(items);
  assert.equal(metrics.totalAssets.confirmation, CONFIRMATION.CROSS_CHECKED, 'proven by the balance sheet');
  assert.equal(metrics.cash.confirmation, CONFIRMATION.UNCHECKED, 'a claim of proof is not proof');
  assert.equal(metrics.operatingCashFlow.confirmation, CONFIRMATION.UNCHECKED);
  assert.equal(metrics.profitAfterTax.confirmation, CONFIRMATION.REVIEWED, 'you may say you looked');
  assert.ok(metrics.totalAssets.confirmedAt, 'when it was confirmed is recorded');

  assert.deepEqual(confirmationSummary(metrics), {
    'cross-checked': 3, 'exact-match': 0, reviewed: 1, unchecked: 2, total: 6, trusted: 4,
  });
});
