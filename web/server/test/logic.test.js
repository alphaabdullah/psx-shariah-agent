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
import { buildMetrics, addDocument, emptyDossier, setPosition, removeDocument, safeTicker, pickLatest } from '../src/lib/dossier.js';
import { createMemoryStore } from '../src/store/memoryStore.js';
import { createFileStore } from '../src/store/fileStore.js';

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
