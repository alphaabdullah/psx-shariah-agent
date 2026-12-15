// Shows what the arithmetic checks found. Silence means nothing contradicted, which is not the
// same as "everything is correct" — that is what the figures table is for.
export default function Checks({ checks }) {
  if (!checks?.length) return null;
  const errors = checks.filter((c) => c.level === 'error');
  return (
    <div className={`checks ${errors.length ? 'bad' : 'warn'}`}>
      <strong>
        {errors.length
          ? `${errors.length} figure${errors.length > 1 ? 's do' : ' does'} not add up`
          : 'Worth a second look'}
      </strong>
      <ul>
        {checks.map((c) => (
          <li key={c.title}>
            <span className={`dot ${c.level === 'error' ? 'bad' : 'ok'}`} />
            <strong>{c.title}.</strong> {c.detail}
          </li>
        ))}
      </ul>
    </div>
  );
}
