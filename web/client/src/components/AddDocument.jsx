// Upload an annual / quarterly report, review the figures the server found, fix anything wrong, then save.
// A scanned report takes an extra step: you say which pages hold the statements, and those pages are
// read by OCR. Every OCR'd figure comes with a picture of the line it was read from.
import { useState } from 'react';
import { api } from '../api.js';
import Checks from './Checks.jsx';

const UNITS = ['thousand', 'million', 'billion', 'crore', 'rupees'];

/** How many pages a spec like "9-12,18" asks for, so the wait can be predicted. */
function countPages(spec) {
  const seen = new Set();
  for (const part of String(spec).split(',')) {
    const range = part.trim().match(/^(\d+)\s*-\s*(\d+)$/);
    if (range) for (let n = Number(range[1]); n <= Number(range[2]) && n - Number(range[1]) < 200; n += 1) seen.add(n);
    else if (/^\d+$/.test(part.trim())) seen.add(Number(part.trim()));
  }
  return seen.size;
}
const roughTime = (pages) => (pages <= 1 ? 'a few seconds' : pages < 25 ? `about ${Math.round(pages * 2.5)} seconds` : `about ${Math.ceil((pages * 2.5) / 60)} minutes`);

export default function AddDocument({ ticker, onSaved }) {
  const [kind, setKind] = useState('annual');
  const [period, setPeriod] = useState('');
  const [scope, setScope] = useState('standalone');
  const [result, setResult] = useState(null);
  const [items, setItems] = useState([]);
  const [checks, setChecks] = useState([]);
  const [review, setReview] = useState(null);
  const [showAll, setShowAll] = useState(false);
  const [scan, setScan] = useState(null);       // { uploadId, pageCount, reason }
  const [pageSpec, setPageSpec] = useState('');
  const [suggestion, setSuggestion] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [text, setText] = useState('');

  const accept = (data) => {
    setResult(data);
    setChecks(data.checks ?? []);
    setReview(data.review ?? null);
    setShowAll(false);
    setItems(data.findings.map((f) => ({ ...f, keep: true, unit: f.unit ?? (f.perShare ? null : '') })));
  };

  // Mark a figure as looked at. Only you can do this; the server decides the rest.
  const markReviewed = (i) => edit(i, { confirmation: 'reviewed', needsReview: false });

  const run = async (label, call) => {
    setBusy(label);
    setError('');
    try {
      return await call();
    } catch (e) {
      setError(e.message);
      return null;
    } finally {
      setBusy('');
    }
  };

  const reset = () => {
    setResult(null);
    setItems([]);
    setChecks([]);
    setReview(null);
    setShowAll(false);
    setScan(null);
    setSuggestion(null);
    setPageSpec('');
  };

  const onFile = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    reset();
    if (!period) {
      const guess = file.name.match(/(20\d{2})/);
      if (guess) setPeriod(kind === 'annual' ? `FY${guess[1]}` : guess[1]);
    }
    const form = new FormData();
    form.append('file', file);
    form.append('prefer', scope);
    const data = await run('Reading the file…', () => api.extractReport(form));
    if (!data) return;
    if (data.scanned) setScan(data);
    else accept(data);
  };

  const onPaste = async () => {
    reset();
    const form = new FormData();
    form.append('text', text);
    form.append('prefer', scope);
    const data = await run('Reading…', () => api.extractReport(form));
    if (data) accept(data);
  };

  const findPages = async () => {
    const data = await run(`Looking through all ${scan.pageCount} pages… about a second a page.`,
      () => api.findPages(scan.uploadId));
    if (!data) return;
    setSuggestion(data);
    if (data.statements.length) setPageSpec(data.statements.map((s) => s.page).join(','));
    else if (data.others.length) setPageSpec(data.others.slice(0, 12).join(','));
  };

  const readPages = async () => {
    const n = countPages(pageSpec);
    const data = await run(`Reading ${n} page${n === 1 ? '' : 's'}… ${roughTime(n)}.`,
      () => api.ocrPages(scan.uploadId, pageSpec, scope));
    if (data) accept(data);
  };

  const addPages = (list) => setPageSpec((current) => {
    const have = new Set(current.split(',').map((x) => x.trim()).filter(Boolean));
    for (const p of list) have.add(String(p));
    return [...have].sort((a, b) => Number(a) - Number(b)).join(',');
  });

  const switchScope = (next) => {
    setScope(next);
    if (!result) return;
    if (result.ocr) run('Re-reading…', () => api.ocrPages(scan.uploadId, pageSpec, next)).then((d) => d && accept(d));
    else run('Re-reading…', () => api.reExtract(result.uploadId, next)).then((d) => d && accept(d));
  };

  const edit = (i, patch) => setItems((all) => all.map((it, n) => (n === i ? { ...it, ...patch } : it)));

  // Statements state one unit for the whole page, so setting them one by one is just typing.
  const setAllUnits = (unit) => setItems((all) => all.map((it) => (it.perShare ? it : { ...it, unit })));
  const unitsMissing = items.filter((it) => !it.perShare && !it.unit).length;

  const save = async () => {
    const saved = await run('Saving…', () => api.saveDocument(ticker, {
      kind, period, scope, filename: result?.filename, items,
    }));
    if (!saved) return;
    reset();
    setPeriod('');
    onSaved();
  };

  return (
    <section className="panel">
      <h2>Add a report</h2>
      <div className="row">
        <label>Type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="annual">Annual report</option>
            <option value="quarterly">Quarterly report</option>
          </select>
        </label>
        <label>Period
          <input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder={kind === 'annual' ? 'FY2025' : 'Q1 FY2026'} />
        </label>
        <label>Statements
          <select value={scope} onChange={(e) => switchScope(e.target.value)} disabled={Boolean(busy)}>
            <option value="standalone">Standalone (unconsolidated)</option>
            <option value="consolidated">Consolidated</option>
          </select>
        </label>
        <label className="file"><span>Choose PDF</span>
          <input type="file" accept="application/pdf" onChange={onFile} disabled={Boolean(busy)} />
        </label>
      </div>
      <details>
        <summary>or paste text instead</summary>
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste statement text here" />
        <button onClick={onPaste} disabled={Boolean(busy) || !text.trim()}>Read pasted text</button>
      </details>
      {busy && <p className="working">{busy}</p>}
      {error && <p className="error">{error}</p>}

      {scan && !result && (
        <div className="panel inner">
          <h3>This is a scanned report</h3>
          <p className="muted">{scan.reason}</p>
          <p>
            It can still be read, by recognising the text in the pictures. Tell me which of its {scan.pageCount} pages
            to read: the balance sheet, the profit and loss and the cash flow statement at least, plus any note pages
            holding figures you want. Up to 40 pages, at roughly two and a half seconds each.
          </p>
          <div className="row">
            <label>Pages
              <input value={pageSpec} onChange={(e) => setPageSpec(e.target.value)} placeholder="e.g. 9-12 or 14,15,18" />
            </label>
            <button onClick={readPages} disabled={Boolean(busy) || !pageSpec.trim()}>
              Read {countPages(pageSpec) || ''} page{countPages(pageSpec) === 1 ? '' : 's'}
            </button>
            <button className="secondary" onClick={findPages} disabled={Boolean(busy)}>Find them for me</button>
          </div>
          <p className="muted">
            Use the page numbers your PDF reader shows, not the numbers printed on the pages.
            {countPages(pageSpec) > 0 && ` This will take ${roughTime(countPages(pageSpec))}.`}
          </p>

          {suggestion && (
            <div className="suggestion">
              {suggestion.statements.length ? (
                <>
                  <strong>The statements look like they are on these pages:</strong>
                  <ul>
                    {suggestion.statements.map((s) => (
                      <li key={s.page}>page {s.page} — {s.heading} <span className="muted">({s.figures} rows of figures)</span></li>
                    ))}
                  </ul>
                </>
              ) : (
                <strong>No clear statement headings found. Try the pages listed below, or look yourself.</strong>
              )}
              {suggestion.others.length > 0 && (
                <p className="muted">
                  Other pages holding figures, usually the notes: {suggestion.others.join(', ')}.{' '}
                  <button className="link plain" onClick={() => addPages(suggestion.others)}>Add these too</button>
                  {' '}({roughTime(countPages(pageSpec) + suggestion.others.length)} in total)
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {result && (
        <>
          <h3>Check the figures</h3>
          <p className="muted">
            {result.filename}
            {result.ocr
              ? ` — read from the scan of page${result.pagesRead.length > 1 ? 's' : ''} ${result.pagesRead.join(', ')}, ${result.confidence}% confidence.`
              : ` — ${result.pageCount} pages read.`}
            {' '}Untick anything wrong, fix numbers, and set the unit shown in the statement heading
            ("Rupees in thousand" means thousand).
          </p>

          {items.some((it) => !it.perShare) && (
            <div className="row unitbar">
              <label>Set every figure's unit to
                <select
                  value={items.find((it) => !it.perShare)?.unit || ''}
                  onChange={(e) => setAllUnits(e.target.value)}
                >
                  <option value="">choose…</option>
                  {UNITS.map((u) => <option key={u}>{u}</option>)}
                </select>
              </label>
              <span className="muted">
                {unitsMissing
                  ? `${unitsMissing} figure${unitsMissing === 1 ? '' : 's'} still without a unit. `
                  : 'All units set. '}
                Full rupee amounts, with no "Rupees in thousand" heading, means <strong>rupees</strong>.
              </span>
            </div>
          )}

          <Checks checks={checks} />
          {result.warnings.map((w) => <p key={w} className="warn">{w}</p>)}

          {(() => {
            const pending = items.filter((it) => it.needsReview);
            const settled = items.filter((it) => !it.needsReview);
            const shown = showAll ? items : pending;
            return (
              <>
                {settled.length > 0 && (
                  <div className="confirmed">
                    <strong>{settled.length} figure{settled.length === 1 ? '' : 's'} confirmed already</strong>
                    <ul>
                      {settled.map((it) => (
                        <li key={it.metric}>
                          <span className="dot good" />
                          {it.label} <strong>{Number(it.current).toLocaleString('en-US')}</strong>
                          <span className="muted">
                            {it.confirmation === 'cross-checked'
                              ? ' — proven by the other figures (the balance sheet adds up)'
                              : it.confirmation === 'exact-match'
                                ? ' — read straight from the text of the PDF, nothing to misread'
                                : ' — you checked this'}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {pending.length > 0 && !showAll && (
                  <p className="needs">
                    <strong>{pending.length} figure{pending.length === 1 ? '' : 's'} need{pending.length === 1 ? 's' : ''} your eyes.</strong>{' '}
                    Nothing else in the document confirms {pending.length === 1 ? 'it' : 'them'}, so compare against the picture.
                  </p>
                )}
                {pending.length === 0 && !showAll && (
                  <p className="ok">Every figure is confirmed. Nothing needs checking.</p>
                )}

                {shown.length > 0 && (
                  <div className="scroll">
                    <table>
                      <thead>
                        <tr><th /><th>Figure</th><th>Current</th><th>Prior</th><th>Unit</th><th>Where found</th></tr>
                      </thead>
                      <tbody>
                        {shown.map((it) => {
                          const i = items.indexOf(it);
                          return (
                            <tr key={it.metric} className={it.keep ? '' : 'off'}>
                              <td><input type="checkbox" checked={it.keep} onChange={(e) => edit(i, { keep: e.target.checked })} aria-label={`Keep ${it.label}`} /></td>
                              <td>
                                {it.label}<br />
                                <span className={`pill ${it.needsReview ? 'missing' : 'good'}`}>{it.confirmation}</span>
                                {it.needsReview && (
                                  <><br /><button className="link plain" onClick={() => markReviewed(i)}>Looks right</button></>
                                )}
                              </td>
                              <td><input className="num" type="number" step="any" value={it.current ?? ''} onChange={(e) => edit(i, { current: e.target.value, confirmation: 'reviewed', needsReview: false })} /></td>
                              <td><input className="num" type="number" step="any" value={it.prior ?? ''} onChange={(e) => edit(i, { prior: e.target.value, confirmation: 'reviewed', needsReview: false })} /></td>
                              <td>
                                {it.perShare ? <span className="muted">Rs / share</span> : (
                                  <select value={it.unit ?? ''} onChange={(e) => edit(i, { unit: e.target.value })}>
                                    <option value="">choose…</option>
                                    {UNITS.map((u) => <option key={u}>{u}</option>)}
                                  </select>
                                )}
                              </td>
                              <td className="small">
                                p.{it.page}: {it.line}
                                {it.crop && (
                                  <a href={it.crop} target="_blank" rel="noreferrer" title="Open this line full size">
                                    <img className="crop" src={it.crop} alt={`the line on page ${it.page} this figure was read from`} />
                                  </a>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}

                <p>
                  <button className="link plain" onClick={() => setShowAll((v) => !v)}>
                    {showAll ? 'Show only what needs checking' : `Show all ${items.length} figures`}
                  </button>
                </p>
              </>
            );
          })()}

          <button onClick={save} disabled={Boolean(busy) || !period.trim()}>Save to {ticker}</button>{' '}
          <button className="secondary" onClick={reset}>Discard</button>
          {!period.trim() && <span className="muted"> Enter the period first.</span>}
          {items.some((it) => it.needsReview) && (
            <p className="muted save-note">
              Saving now keeps the unchecked figures too, marked as unchecked. The agent will leave
              those out of its buy and sell rules until you confirm them.
            </p>
          )}
        </>
      )}
    </section>
  );
}
