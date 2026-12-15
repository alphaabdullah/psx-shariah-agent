// Starts the server: picks where data is kept, then listens on a port.
//
//   (nothing)   save to files in web/data  <- the default, nothing to install
//   --memory    keep in memory, lost when the server stops (tests only; "npm run start:nosave")
//   --mongo     use MongoDB (also chosen automatically if MONGODB_URI is set in server/.env)
import 'dotenv/config';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createApp } from './app.js';
import { createFileStore } from './store/fileStore.js';
import { createMemoryStore } from './store/memoryStore.js';
import { stopOcr } from './lib/ocr.js';

// Port: --port 5060 on the command line, or PORT in .env, otherwise 5050.
const portFlag = process.argv.indexOf('--port');
const PORT = Number(portFlag !== -1 ? process.argv[portFlag + 1] : process.env.PORT) || 5050;

const here = path.dirname(fileURLToPath(import.meta.url));
const clientDir = path.resolve(here, '../../client/dist');
const dataDir = process.env.DATA_DIR
  ? path.resolve(process.env.DATA_DIR)
  : path.resolve(here, '../../data');

const useMemory = process.argv.includes('--memory') || process.env.STORE === 'memory';
const useMongo = process.argv.includes('--mongo') || process.env.STORE === 'mongo' || Boolean(process.env.MONGODB_URI);

let store;
if (useMemory) {
  store = createMemoryStore();
  console.log('\n  ******************************************************************');
  console.log('  *  NOTHING WILL BE SAVED. Everything you enter is kept in       *');
  console.log('  *  memory only and is lost when this server stops.              *');
  console.log('  *  Stop and run "npm start" instead to save your work.          *');
  console.log('  ******************************************************************\n');
} else if (useMongo) {
  const MONGODB_URI = process.env.MONGODB_URI || 'mongodb://127.0.0.1:27017/psx_research';
  try {
    const { default: mongoose } = await import('mongoose');
    const { createMongoStore } = await import('./store/mongoStore.js');
    await mongoose.connect(MONGODB_URI, { serverSelectionTimeoutMS: 5000 });
    store = createMongoStore();
    console.log(`Saving to MongoDB: ${mongoose.connection.name}`);
  } catch (err) {
    console.error('\nCould not connect to MongoDB.');
    console.error(`  Tried: ${MONGODB_URI}`);
    console.error(`  Reason: ${err.message}`);
    console.error('\nFix: start MongoDB, or put a MongoDB Atlas connection string in server/.env as MONGODB_URI.');
    console.error('Or remove MONGODB_URI from server/.env to save to files instead (nothing to install).\n');
    process.exit(1);
  }
} else {
  store = createFileStore(dataDir);
  console.log(`Your work is saved in: ${dataDir}`);
}

// Note: do NOT pass a callback to listen(). Express also calls that callback when the port is busy,
// which would print "running" over a server that never started. The 'listening' event is accurate.
const server = createApp({ store, clientDir }).listen(PORT);

// Reading a scanned report can take a minute or two, so allow long requests.
server.requestTimeout = 15 * 60 * 1000;
server.headersTimeout = 15 * 60 * 1000 + 5000;

server.on('listening', () => {
  console.log(`PSX Research Desk running on http://localhost:${PORT}`);
});

server.on('error', (err) => {
  if (err.code === 'EADDRINUSE') {
    console.error(`\nPort ${PORT} is already being used by another program, so this site cannot start there.`);
    console.error('Run it on a different port instead, for example:');
    console.error('  npm start -- --port 5060      (then open http://localhost:5060)\n');
    process.exit(1);
  }
  throw err;
});

// Ctrl+C: close tidily, including the OCR engine's background thread.
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, async () => {
    server.close();
    await stopOcr();
    process.exit(0);
  });
}
