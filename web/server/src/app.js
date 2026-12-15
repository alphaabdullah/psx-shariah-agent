// Builds the Express app. Everything it needs is passed in, so tests can supply a memory store.
import express from 'express';
import cors from 'cors';
import fs from 'node:fs';
import path from 'node:path';
import { kmiRoutes } from './routes/kmi.js';
import { reportRoutes } from './routes/reports.js';
import { dossierRoutes } from './routes/dossiers.js';
import { createUploadCache, HttpError } from './lib/http.js';
import { fetchPrice } from './lib/price.js';
import { safeTicker } from './lib/dossier.js';

export function createApp({ store, fetchImpl = fetch, clientDir = null }) {
  const app = express();
  app.use(cors());
  app.use(express.json({ limit: '10mb' }));

  const cache = createUploadCache();

  app.get('/api/health', (_req, res) => res.json({ ok: true, store: store.name }));
  app.use('/api/kmi', kmiRoutes({ store }));
  app.use('/api/reports', reportRoutes({ cache }));
  app.use('/api/dossiers', dossierRoutes({ store }));

  app.get('/api/price/:ticker', async (req, res) => {
    const ticker = safeTicker(req.params.ticker);
    if (!ticker) throw new HttpError(400, 'Invalid ticker.');
    try {
      res.json(await fetchPrice(ticker, fetchImpl));
    } catch (err) {
      throw new HttpError(502, `Could not fetch the live price: ${err.message}`);
    }
  });

  app.use('/api', (_req, _res, next) => next(new HttpError(404, 'No such API route.')));

  // The built React app is served by this same server, on the same port, always.
  if (clientDir && fs.existsSync(path.join(clientDir, 'index.html'))) {
    app.use(express.static(clientDir));
    // Any other address (e.g. /shariah) is a React page, so send index.html and let React decide.
    // Note: the file name and `root` are passed separately on purpose. Passing one full path makes
    // Express refuse it with 404 when any folder in the path starts with a dot (such as .gemini).
    app.use((req, res, next) => (req.method === 'GET' ? res.sendFile('index.html', { root: clientDir }) : next()));
  }

  // Error handler: always answer with JSON like { error: "..." }.
  // eslint-disable-next-line no-unused-vars
  app.use((err, _req, res, _next) => {
    const status = err.status || (err.type === 'entity.parse.failed' ? 400 : err.code === 'LIMIT_FILE_SIZE' ? 413 : 500);
    if (status === 500) console.error(err);
    res.status(status).json({ error: err.message || 'Something went wrong', details: err.details });
  });

  return app;
}
