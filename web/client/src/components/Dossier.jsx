// One company's page: Shariah status, your position, saved documents, and the verdict.
import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../api.js';
import AddDocument from './AddDocument.jsx';
import VerdictCard from './VerdictCard.jsx';

const DEFAULT_RULES = { buyScorePct: 70, holdScorePct: 45, sellScorePct: 30, peGood: 10, peOk: 15 };
const RULE_LABELS = {
  buyScorePct: 'Score for BUY (%)', holdScorePct: 'Score for HOLD (%)', sellScorePct: 'Below this: SELL (%)', peGood: 'P/E counted as cheap', peOk: 'P/E counted as acceptable',
};

function loadRules() {
  try {
    return { ...DEFAULT_RULES, ...JSON.parse(localStorage.getItem('psx-rules') || '{}') };
  } catch {
    return DEFAULT_RULES;
  }
}

const pct = (v) => (v == null ? '–' : `${v.toFixed(1)}%`);
const num = (v, d = 2) => (v == null ? '–' : v.toFixed(d));
const mil = (v) => (v == null ? '–' : `${(v / 1e6).toLocaleString('en-US', { maximumFractionDigits: 0 })}m`);

export default function Dossier() {
  const { ticker: raw } = useParams();
  const ticker = raw.toUpperCase();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [verdict, setVerdict] = useState(null);
  const [price, setPrice] = useState('');
  const [priceNote, setPriceNote] = useState('');
  const [shares, setShares] = useState('');
  const [avg, setAvg] = useState('');
  const [rules, setRules] = useState(loadRules);

  const load = useCallback(async () => {
    setError('');
    try {
      const d = await api.getDossier(ticker);
      setData(d);
      setShares(d.dossier.position?.shares ?? '');
      setAvg(d.dossier.position?.avgPrice ?? '');
    } catch (e) {
      setError(e.message);
    }
  }, [ticker]);

  useEffect(() => {
    setData(null);
    setVerdict(null);
    setPrice('');
    load();
  }, [load]);

  const assess = useCallback(async () => {
    try {
      const r = await api.assess(ticker, { price: price || null, shares: Number(shares) || 0, avgPrice: avg === '' ? null : Number(avg), rules });
      setVerdict(r.verdict);
    } catch (e) {
      setError(e.message);
    }
  }, [ticker, price, shares, avg, rules]);

  useEffect(() => {
    if (data) assess();
  }, [data, assess]);

  const fetchPrice = async () => {
    setPriceNote('Fetching…');
    try {
      const p = await api.livePrice(ticker);
      setPrice(String(p.price));
      setPriceNote(`${p.source}${p.asOf ? `, ${p.asOf}` : ''}`);
    } catch (e) {
      setPriceNote(e.message);
    }
  };

  const savePosition = async () => {
    await api.savePosition(ticker, shares, avg);
    setPriceNote('Position saved.');
  };

  const changeRule = (key, value) => {
    const next = { ...rules, [key]: Number(value) };
    setRules(next);
    try {
      localStorage.setItem('psx-rules', JSON.stringify(next));
    } catch {
      /* storage can be unavailable */
    }
  };

  const remove = async (id) => {
    await api.deleteDocument(ticker, id);
    load();
  };

  if (error && !data) return <p className="error">{error}</p>;
  if (!data) return <p>Loading…</p>;
  const { dossier, kmiRow } = data;

  return (
    <>
      <h1>
        {ticker}{' '}
        {kmiRow ? (
          <span className={`pill ${kmiRow.status === 'Compliant' ? 'good' : kmiRow.status === 'Non-Compliant' ? 'bad' : 'missing'}`}>{kmiRow.status}</span>
        ) : (
          <span className="pill missing">not in Shariah list</span>
        )}
      </h1>
      {kmiRow && <p className="muted">{kmiRow.name} · debt/assets {pct(kmiRow.debtToAssetsPct)} · non-compliant income {pct(kmiRow.nonCompliantIncomePct)}</p>}
      {error && <p className="error">{error}</p>}

      <section className="panel">
        <h2>Your position and price</h2>
        <div className="row">
          <label>Shares owned<input className="num" type="number" min="0" value={shares} onChange={(e) => setShares(e.target.value)} placeholder="0 if researching" /></label>
          <label>Average buy price<input className="num" type="number" min="0" step="any" value={avg} onChange={(e) => setAvg(e.target.value)} /></label>
          <label>Current price (Rs)<input className="num" type="number" min="0" step="any" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
          <button className="secondary" onClick={fetchPrice}>Get live price</button>
          <button className="secondary" onClick={savePosition}>Save position</button>
        </div>
        {priceNote && <p className="muted">{priceNote}</p>}
      </section>

      <VerdictCard verdict={verdict} />

      <details className="panel">
        <summary>Your thresholds</summary>
        <p className="muted">These are your own rules. Changing them re-scores instantly and is remembered in this browser.</p>
        <div className="row">
          {Object.entries(RULE_LABELS).map(([k, label]) => (
            <label key={k}>{label}<input className="num" type="number" value={rules[k]} onChange={(e) => changeRule(k, e.target.value)} /></label>
          ))}
          <button className="secondary" onClick={() => { setRules(DEFAULT_RULES); try { localStorage.removeItem('psx-rules'); } catch { /* ignore */ } }}>Reset</button>
        </div>
      </details>

      <section className="panel">
        <h2>Saved documents</h2>
        {dossier.documents.length === 0 ? (
          <p>No reports yet. Add one below.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead><tr><th>Period</th><th>Type</th><th>Profit after tax</th><th>Profit growth</th><th>Net margin</th><th>ROE</th><th>Debt/Equity</th><th>EPS</th><th></th></tr></thead>
              <tbody>
                {dossier.documents.map((d) => (
                  <tr key={d.id}>
                    <td><strong>{d.period}</strong></td>
                    <td>{d.kind}{d.scope === 'consolidated' ? ' (consol.)' : ''}</td>
                    <td>{mil(d.summary.profitAfterTax)}</td>
                    <td>{pct(d.summary.profitGrowthPct)}</td>
                    <td>{pct(d.summary.netMarginPct)}</td>
                    <td>{pct(d.summary.roePct)}</td>
                    <td>{num(d.summary.debtToEquity)}</td>
                    <td>{num(d.summary.eps)}</td>
                    <td><button className="link" onClick={() => remove(d.id)}>Delete</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <AddDocument ticker={ticker} onSaved={load} />
    </>
  );
}
