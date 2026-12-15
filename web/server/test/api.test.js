import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import os from 'node:os';
import { createApp } from '../src/app.js';
import { createMemoryStore } from '../src/store/memoryStore.js';
import { stopOcr } from '../src/lib/ocr.js';

const fx = (n) => fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures', n));
let server, base;
const fakeFetch = async () => ({ ok: true, status: 200, text: async () => '<div class="quote__close">Rs.1,234.50</div><div class="quote__date">As of Dec 10, 2026</div>' });

before(async () => {
  const app = createApp({ store: createMemoryStore(), fetchImpl: fakeFetch });
  await new Promise((r) => { server = app.listen(0, r); });
  base = `http://127.0.0.1:${server.address().port}`;
});
after(async () => {
  server.close();
  await stopOcr(); // the OCR worker is a background thread; without this the test run never ends
});

const send = (p, opts = {}) => fetch(base + p, {
  ...opts,
  headers: opts.body && !(opts.body instanceof FormData) ? { 'content-type': 'application/json' } : undefined,
  body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
});
const upload = (p, name, extra = {}) => {
  const f = new FormData();
  f.append('file', new Blob([fx(name)], { type: 'application/pdf' }), name);
  for (const [k, v] of Object.entries(extra)) f.append(k, v);
  return send(p, { method: 'POST', body: f });
};

test('health and unknown routes are JSON', async () => {
  assert.equal((await (await send('/api/health')).json()).store, 'memory');
  const r = await send('/api/nope');
  assert.equal(r.status, 404);
  assert.ok((await r.json()).error);
});

test('full flow: import KMI, extract report, save, assess', async () => {
  const preview = await upload('/api/kmi/preview', 'kmi_notice.pdf');
  assert.equal(preview.status, 200);
  const previewBody = await preview.json();
  const { table } = previewBody;
  assert.equal(table.rows.length, 6);
  // The fixture states 2 constituents but has 4 compliant rows, so the cross-check must NOT pass.
  assert.deepEqual(previewBody.notes, []);
  assert.ok(previewBody.warnings.some((w) => /2 index constituents/.test(w)));
  assert.equal((await send('/api/kmi/EFERT')).status, 404); // nothing saved yet
  assert.equal((await send('/api/kmi', { method: 'PUT', body: { table } })).status, 200);
  assert.equal((await (await send('/api/kmi/efert')).json()).status, 'Compliant');

  const ex = await upload('/api/reports/extract', 'annual_report.pdf');
  const data = await ex.json();
  assert.equal(data.findings.find((f) => f.metric === 'profitAfterTax').current, 35000);
  const again = await (await send(`/api/reports/${data.uploadId}/extract`, { method: 'POST', body: { prefer: 'consolidated' } })).json();
  assert.equal(again.findings.find((f) => f.metric === 'profitAfterTax').current, 77000);
  assert.equal((await send('/api/reports/nope/extract', { method: 'POST', body: {} })).status, 404);

  const items = data.findings.map((f) => ({ ...f, keep: true, currentPkr: 1 }));
  const save = await send('/api/dossiers/efert/documents', { method: 'POST', body: { kind: 'annual', period: 'FY2025', items } });
  assert.equal(save.status, 201);
  const d = await (await send('/api/dossiers/EFERT')).json();
  assert.equal(d.dossier.documents.length, 1);
  assert.equal(d.dossier.documents[0].metrics.revenue.currentPkr, 195310 * 1000); // server recomputed
  assert.equal(d.kmiRow.ticker, 'EFERT');

  await send('/api/dossiers/EFERT/position', { method: 'PUT', body: { shares: 100, avgPrice: 80 } });
  const a = await (await send('/api/dossiers/EFERT/assess', { method: 'POST', body: { price: 100 } })).json();
  assert.ok(['BUY', 'HOLD', 'WAIT', 'SELL'].includes(a.verdict.action));
  assert.equal(a.verdict.basis.annual, 'FY2025');
  assert.equal((await (await send('/api/dossiers')).json()).dossiers[0].ticker, 'EFERT');

  assert.equal((await send(`/api/dossiers/EFERT/documents/${d.dossier.documents[0].id}`, { method: 'DELETE' })).status, 204);
});

test('a scanned PDF is held for OCR instead of being refused', async () => {
  const res = await upload('/api/reports/extract', 'scanned_statement.pdf');
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.scanned, true);
  assert.equal(body.pageCount, 2);
  assert.match(body.reason, /scanned/i);
  assert.ok(body.uploadId);

  // Pages are required, and must be sane.
  const none = await send(`/api/reports/${body.uploadId}/ocr`, { method: 'POST', body: {} });
  assert.equal(none.status, 400);
  assert.match((await none.json()).error, /which pages/i);
  assert.equal((await send('/api/reports/nope/ocr', { method: 'POST', body: { pages: '1' } })).status, 404);
});

// Running the OCR engine needs a language file, so this is opt-in:
//   OCR_TEST=1 npm test        (downloads ~15 MB the first time)
test('OCR reads a scanned statement end to end', { skip: !process.env.OCR_TEST }, async () => {
  const started = await (await upload('/api/reports/extract', 'scanned_statement.pdf')).json();
  const res = await send(`/api/reports/${started.uploadId}/ocr`, { method: 'POST', body: { pages: '1-2' } });
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.ocr, true);
  assert.deepEqual(body.pagesRead, [1, 2]);
  assert.ok(body.confidence > 50, `confidence was ${body.confidence}`);

  const get = (m) => body.findings.find((f) => f.metric === m);
  assert.equal(get('revenue').current, 195310);
  assert.equal(get('profitAfterTax').current, 35000);
  assert.equal(get('totalAssets').current, 500000);
  assert.ok(body.findings.every((f) => f.fromOcr && f.confidence === 'low'));
  assert.ok(get('revenue').crop.startsWith('data:image/png;base64,'), 'each figure carries a picture of its line');
  assert.match(body.warnings[0], /OCR/);
});

test('validation errors', async () => {
  assert.equal((await send('/api/dossiers/bad!ticker')).status, 400);
  assert.equal((await send('/api/dossiers/ABC/documents', { method: 'POST', body: { kind: 'x', period: 'FY1', items: [] } })).status, 400);
  assert.equal((await send('/api/dossiers/ABC/documents', { method: 'POST', body: { kind: 'annual', period: '', items: [] } })).status, 400);
  assert.equal((await send('/api/dossiers/ABC/documents', { method: 'POST', body: { kind: 'annual', period: 'FY1', items: [{ metric: 'revenue', current: 5 }] } })).status, 400);
  assert.equal((await send('/api/kmi', { method: 'PUT', body: { table: { rows: [] } } })).status, 400);
  assert.equal((await send('/api/kmi/preview', { method: 'POST', body: {} })).status, 400);
  const garbage = new FormData();
  garbage.append('file', new Blob(['not a pdf'.repeat(50)]), 'x.pdf');
  assert.ok((await send('/api/reports/extract', { method: 'POST', body: garbage })).status >= 400);
});

test('pasted text works and price fetch uses the injected fetch', async () => {
  const text = fs.readFileSync(new URL('./fixtures/pasted.txt', import.meta.url), 'utf8');
  const r = await send('/api/reports/extract', { method: 'POST', body: { text } });
  assert.equal(r.status, 200);
  const p = await (await send('/api/price/efert')).json();
  assert.equal(p.price, 1234.5);
});


// The project can live in a folder whose name starts with a dot (e.g. .gemini). Express refuses to
// send a file when the whole path is given and any folder in it is a dot-folder, so page addresses
// such as /shariah returned 404. This checks the React pages are served from such a location.
test('React pages are served when the project sits in a dot-folder', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'psx-'));
  const clientDir = path.join(dir, '.hidden', 'dist');
  fs.mkdirSync(clientDir, { recursive: true });
  fs.writeFileSync(path.join(clientDir, 'index.html'), '<!doctype html><title>app</title>');

  const app = createApp({ store: createMemoryStore(), clientDir });
  const srv = await new Promise((done) => { const s = app.listen(0, () => done(s)); });
  const root = `http://127.0.0.1:${srv.address().port}`;
  try {
    for (const page of ['/', '/shariah', '/company/EFERT']) {
      const res = await fetch(root + page);
      assert.equal(res.status, 200, `${page} should serve the React app`);
      assert.match(res.headers.get('content-type'), /text\/html/);
    }
    assert.equal((await fetch(`${root}/api/nope`)).status, 404);
  } finally {
    srv.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
