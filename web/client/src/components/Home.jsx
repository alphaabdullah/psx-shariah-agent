import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api.js';

export default function Home() {
  const [dossiers, setDossiers] = useState(null);
  const [kmi, setKmi] = useState(undefined);
  const [error, setError] = useState('');

  useEffect(() => {
    Promise.all([api.listDossiers(), api.getKmi()])
      .then(([d, k]) => {
        setDossiers(d.dossiers);
        setKmi(k.table);
      })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!dossiers) return <p>Loading…</p>;

  return (
    <>
      <h1>Companies</h1>
      {!kmi && (
        <div className="notice">
          No Shariah list yet. <Link to="/shariah">Import the latest PSX KMI notice</Link> first, so every verdict can check Shariah status.
        </div>
      )}
      {dossiers.length === 0 ? (
        <p>Nothing saved yet. Type a ticker in the box above to start a company file, then add its annual or quarterly report.</p>
      ) : (
        <ul className="cards">
          {dossiers.map((d) => (
            <li key={d.ticker}>
              <Link to={`/company/${d.ticker}`}>
                <strong>{d.ticker}</strong>
                <span>{d.documentCount} document{d.documentCount === 1 ? '' : 's'}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
