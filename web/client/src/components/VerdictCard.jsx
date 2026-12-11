// Shows the Buy / Hold / Sell / Wait view and, importantly, every number behind it.
const COLORS = { BUY: 'good', HOLD: 'ok', SELL: 'bad', AVOID: 'bad', WAIT: 'missing' };

export default function VerdictCard({ verdict }) {
  if (!verdict) return null;
  return (
    <section className="panel verdict">
      <div className="verdict-head">
        <span className={`big ${COLORS[verdict.action] ?? 'missing'}`}>{verdict.action}</span>
        <div>
          <strong>{verdict.headline}</strong>
          <div className="muted">
            {verdict.scorePct != null ? `Score ${Math.round(verdict.scorePct)}% · ` : ''}confidence {verdict.confidence}
            {verdict.basis.annual ? ` · annual ${verdict.basis.annual}` : ''}{verdict.basis.quarterly ? ` · quarterly ${verdict.basis.quarterly}` : ''}
          </div>
        </div>
      </div>
      <ul className="factors">
        {verdict.factors.map((f) => (
          <li key={f.name}>
            <span className={`dot ${f.status}`} />
            <strong>{f.name}</strong>
            <span className="muted"> {f.detail}</span>
          </li>
        ))}
      </ul>
      {verdict.warnings.map((w) => <p key={w} className="warn">{w}</p>)}
    </section>
  );
}
