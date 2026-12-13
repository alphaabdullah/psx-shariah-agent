// The shell of the website: a top bar and three pages. React Router swaps the page based on the address.
import { useEffect, useState } from 'react';
import { NavLink, Route, Routes, useNavigate } from 'react-router-dom';
import { api } from './api.js';
import Home from './components/Home.jsx';
import Dossier from './components/Dossier.jsx';
import ShariahList from './components/ShariahList.jsx';

export default function App() {
  const [ticker, setTicker] = useState('');
  const [store, setStore] = useState(null);
  const navigate = useNavigate();

  // Tell the user plainly when the server is running without saving anything.
  useEffect(() => {
    api.health().then((h) => setStore(h.store)).catch(() => setStore(null));
  }, []);

  const go = (e) => {
    e.preventDefault();
    const t = ticker.trim().toUpperCase();
    if (t) {
      navigate(`/company/${t}`);
      setTicker('');
    }
  };

  return (
    <>
      <header className="bar">
        <NavLink to="/" className="brand">PSX Research Desk</NavLink>
        <nav>
          <NavLink to="/" end>Companies</NavLink>
          <NavLink to="/shariah">Shariah list</NavLink>
        </nav>
        <form onSubmit={go} className="jump">
          <input value={ticker} onChange={(e) => setTicker(e.target.value)} placeholder="Ticker, e.g. EFERT" aria-label="Open a company by ticker" />
          <button>Open</button>
        </form>
      </header>
      {store === 'memory' && (
        <p className="banner">
          Nothing is being saved. This server is running in memory only, so everything you enter is lost when it stops.
          Stop it and run <code>npm start</code> instead.
        </p>
      )}
      <main>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/company/:ticker" element={<Dossier />} />
          <Route path="/shariah" element={<ShariahList />} />
        </Routes>
      </main>
      <footer>A checklist built from documents you trust. It is not financial or Shariah advice; always confirm with a qualified scholar or adviser.</footer>
    </>
  );
}
