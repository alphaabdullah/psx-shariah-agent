// Upload an annual / quarterly report, review the figures the server found, fix anything wrong, then save.
import { useState } from 'react';
import { api } from '../api.js';

const UNITS = ['thousand', 'million', 'billion', 'crore', 'rupees'];

export default function AddDocument({ ticker, onSaved }) {
  const [kind, setKind] = useState('annual');
  const [period, setPeriod] = useState('');
  const [scope, setScope] = useState('standalone');
  const [result, setResult] = useState(null);
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [text, setText] = useState('');

  const accept = (data) => {
    setResult(data);
    setItems(data.findings.map((f) => ({ ...f, keep: true, unit: f.unit ?? (f.perShare ? null : '') })));
  };

  const run = async (call) => {
    setBusy(true);
    setError('');
    try {
      accept(await call());
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const onFile = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    form.append('prefer', scope);
    if (!period) {
      const guess = file.name.match(/(20\d{2})/);
      if (guess) setPeriod(kind === 'annual' ? `FY${guess[1]}` : guess[1]);
    }
    run(() => api.extractReport(form));
  };

  const onPaste = () => {
    const form = new FormData();
    form.append('text', text);
    form.append('prefer', scope);
    run(() => api.extractReport(form));
  };

  const switchScope = (next) => {
    setScope(next);
    if (result) run(() => api.reExtract(result.uploadId, next));
  };

  const edit = (i, patch) => setItems((all) => all.map((it, n) => (n === i ? { ...it, ...patch } : it)));

  const save = async () => {
    setBusy(true);
    setError('');
    try {
      await api.saveDocument(ticker, { kind, period, scope, filename: result?.filename, items });
      setResult(null);
      setItems([]);
      setPeriod('');
      onSaved();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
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
          <select value={scope} onChange={(e) => switchScope(e.target.value)} disabled={busy}>
            <option value="standalone">Standalone (unconsolidated)</option>
            <option value="consolidated">Consolidated</option>
          </select>
        </label>
        <label className="file"><span>Choose PDF</span>
          <input type="file" accept="application/pdf" onChange={onFile} disabled={busy} />
        </label>
      </div>
      <details>
        <summary>or paste text instead</summary>
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste statement text here (one page per form-feed, or just the statements)" />
        <button onClick={onPaste} disabled={busy || !text.trim()}>Read pasted text</button>
      </details>
      {busy && <p>Working…</p>}
      {error && <p className="error">{error}</p>}

      {result && (
        <>
          <h3>Check the figures</h3>
          <p className="muted">{result.filename}: {result.pageCount} pages read. Untick anything wrong, fix numbers, and set the unit shown in the statement heading ("Rupees in thousand" means thousand).</p>
          {result.warnings.map((w) => <p key={w} className="warn">{w}</p>)}
          <div className="scroll">
            <table>
              <thead><tr><th></th><th>Figure</th><th>Current</th><th>Prior</th><th>Unit</th><th>Where found</th></tr></thead>
              <tbody>
                {items.map((it, i) => (
                  <tr key={it.metric} className={it.keep ? '' : 'off'}>
                    <td><input type="checkbox" checked={it.keep} onChange={(e) => edit(i, { keep: e.target.checked })} aria-label={`Keep ${it.label}`} /></td>
                    <td>{it.label}<br /><span className={`pill ${it.confidence === 'high' ? 'good' : it.confidence === 'medium' ? 'ok' : 'missing'}`}>{it.confidence}</span></td>
                    <td><input className="num" type="number" step="any" value={it.current ?? ''} onChange={(e) => edit(i, { current: e.target.value })} /></td>
                    <td><input className="num" type="number" step="any" value={it.prior ?? ''} onChange={(e) => edit(i, { prior: e.target.value })} /></td>
                    <td>
                      {it.perShare ? <span className="muted">Rs / share</span> : (
                        <select value={it.unit ?? ''} onChange={(e) => edit(i, { unit: e.target.value })}>
                          <option value="">choose…</option>
                          {UNITS.map((u) => <option key={u}>{u}</option>)}
                        </select>
                      )}
                    </td>
                    <td className="small">p.{it.page}: {it.line}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <button onClick={save} disabled={busy || !period.trim()}>Save to {ticker}</button>
          {!period.trim() && <span className="muted"> Enter the period first.</span>}
        </>
      )}
    </section>
  );
}
