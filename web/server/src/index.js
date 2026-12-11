// Starts the server: connects to MongoDB (or uses memory with STORE=memory) and listens on a port.
import 'dotenv/config';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import mongoose from 'mongoose';
import { createApp } from './app.js';
import { createMongoStore } from './store/mongoStore.js';
import { createMemoryStore } from './store/memoryStore.js';

const PORT = Number(process.env.PORT) || 5000;
const MONGODB_URI = process.env.MONGODB_URI || 'mongodb://127.0.0.1:27017/psx_research';
const here = path.dirname(fileURLToPath(import.meta.url));
const clientDir = path.resolve(here, '../../client/dist');

let store;
if (process.env.STORE === 'memory' || process.argv.includes('--memory')) {
  store = createMemoryStore();
  console.log('Using the in-memory store (demo mode): data is lost when the server stops.');
} else {
  try {
    await mongoose.connect(MONGODB_URI, { serverSelectionTimeoutMS: 5000 });
    store = createMongoStore();
    console.log(`Connected to MongoDB: ${mongoose.connection.name}`);
  } catch (err) {
    console.error('\nCould not connect to MongoDB.');
    console.error(`  Tried: ${MONGODB_URI}`);
    console.error(`  Reason: ${err.message}`);
    console.error('\nFix: start MongoDB on your computer, or put a MongoDB Atlas connection string in server/.env as MONGODB_URI.');
    console.error('Just want to look around first? Run with STORE=memory (data is not kept).\n');
    process.exit(1);
  }
}

createApp({ store, clientDir }).listen(PORT, () => {
  console.log(`PSX Research Desk API running on http://localhost:${PORT}`);
});
