// Import a PSX "Re-composition of KMI" notice, preview what was read, then save it as the current list.
import { useEffect, useMemo, useState } from 'react';
import { api } from '../api.js';

export default function ShariahList() {
  const [saved, setSaved] = useState(undefined);
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [text, setText] = useState('');
  const [filter, setFilter] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    api.getKmi().then((r) => setSaved(r.table)).catch((e) => setError(e.message));
  }, []);

  const read = async (form) => {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      setPreview(await api.previewKmi(form));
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
    read(form);
  };

  const onPaste = () => {
    const form = new FormData();
    form.append('text', text);
    read(form);
  };

  const save = async () => {
    setBusy(true);
    try {
      await api.saveKmi(preview.table);
      setSaved(preview.table);
      setPreview(null);
      setMessage('Saved. This is now the list used for every verdict.');
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const shown = preview?.table ?? saved;
  const rows = useMemo(() => {
    if (!shown) return [];
    const f = filter.trim().toLowerCase();
    return shown.rows.filter((r) => !f || r.ticker.toLowerCase().includes(f) || r.name.toLowerCase().includes(f));
  }, [shown, filter]);

  return (
    <>
      <h1>Shariah list</h1>
      <p className="muted">
        Download the latest "Re-composition of KMI" notice from psx.com.pk and drop the PDF here. The ratios and PSX's final status are read from the notice and kept for every verdict.
      </p>

      <section className="panel">
        <label className="file">
          <span>Choose a PDF</span>
          <input type="file" accept="application/pdf" onChange={onFile} disabled={busy} />
        </label>
        <details>
          <summary>or paste text instead</summary>
          <textarea rows={6} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste the text of the notice here" />
          <button onClick={onPaste} disabled={busy || !text.trim()}>Read pasted text</button>
        </details>
        {busy && <p>Reading… large notices take a few seconds.</p>}
        {error && <p className="error">{error}</p>}
        {message && <p className="ok">{message}</p>}
      </section>

      {preview && (
        <section className="panel preview">
          <h2>Check before saving</h2>
          <p>
            <strong>{preview.table.meta.noticeNo ?? 'Notice'}</strong> · {preview.table.meta.kind} · effective {preview.table.meta.effective ?? 'n/a'} · accounts {preview.table.meta.accountsPeriod ?? 'n/a'}
          </p>
          <p>
            {preview.table.meta.rows} companies read: {preview.table.meta.compliant} compliant, {preview.table.meta.nonCompliant} non-compliant, {preview.table.meta.noOpinion} with no opinion.
          </p>
          {(preview.notes ?? []).map((n) => <p key={n} className="ok">{n}</p>)}
          {preview.warnings.map((w) => <p key={w} className="warn">{w}</p>)}
          <button onClick={save} disabled={busy}>Save as current list</button>{' '}
          <button className="secondary" onClick={() => setPreview(null)}>Discard</button>
        </section>
      )}

      {shown ? (
        <>
          <h2>{preview ? 'Preview' : `Saved list: ${shown.meta.noticeNo ?? ''}`}</h2>
          <input className="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search ticker or name" />
          <div className="scroll">
            <table>
              <thead>
                <tr><th>Ticker</th><th>Name</th><th>Status</th><th>Debt/Assets</th><th>Non-halal income</th><th>Rating</th></tr>
              </thead>
              <tbody>
                {rows.slice(0, 300).map((r) => (
                  <tr key={r.ticker}>
                    <td><strong>{r.ticker}</strong></td>
                    <td>{r.name}</td>
                    <td><span className={`pill ${r.status === 'Compliant' ? 'good' : r.status === 'Non-Compliant' ? 'bad' : 'missing'}`}>{r.status}</span></td>
                    <td>{r.debtToAssetsPct != null ? `${r.debtToAssetsPct}%` : '–'}</td>
                    <td>{r.nonCompliantIncomePct != null ? `${r.nonCompliantIncomePct}%${r.provisionalPurification ? ' (prov.)' : ''}` : '–'}</td>
                    <td>{r.ratingStars ? '★'.repeat(r.ratingStars) : r.ratingLabel ?? '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length > 300 && <p className="muted">Showing the first 300 of {rows.length}. Use the search box.</p>}
          </div>
        </>
      ) : (
        saved === null && <p>No list saved yet.</p>
      )}
    </>
  );
}
