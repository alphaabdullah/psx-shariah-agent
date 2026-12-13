// A store that saves to ordinary files on your computer, in the project's "data" folder.
// Nothing to install: this is the default. It has exactly the same methods as the MongoDB store,
// so the rest of the app cannot tell them apart.
//
// Layout:   data/kmi.json              the saved Shariah list
//           data/dossiers/EFERT.json   one file per company
//
// Writes go to a temporary file first and are then renamed over the real one. A rename is a single
// step for the operating system, so a crash mid-save can never leave half a file behind.
import fs from 'node:fs/promises';
import path from 'node:path';

async function readJson(file) {
  try {
    return JSON.parse(await fs.readFile(file, 'utf8'));
  } catch (err) {
    if (err.code === 'ENOENT') return null; // not saved yet
    if (err instanceof SyntaxError) {
      throw new Error(`The saved file ${file} is damaged and could not be read. Delete it and import again.`);
    }
    throw err;
  }
}

async function writeJson(file, value) {
  await fs.mkdir(path.dirname(file), { recursive: true });
  const temp = `${file}.tmp`;
  await fs.writeFile(temp, JSON.stringify(value, null, 2), 'utf8');
  await fs.rename(temp, file);
}

export function createFileStore(dataDir) {
  const kmiFile = path.join(dataDir, 'kmi.json');
  const dossierDir = path.join(dataDir, 'dossiers');
  const dossierFile = (ticker) => path.join(dossierDir, `${ticker}.json`);

  return {
    name: 'file',
    dataDir,

    async getKmi() {
      return readJson(kmiFile);
    },

    async saveKmi(table) {
      const saved = {
        meta: table.meta,
        rows: table.rows,
        kmi30: table.kmi30 ?? [],
        savedAt: new Date().toISOString(),
      };
      await writeJson(kmiFile, saved);
      return saved;
    },

    async getDossier(ticker) {
      return readJson(dossierFile(ticker));
    },

    async saveDossier(dossier) {
      await writeJson(dossierFile(dossier.ticker), dossier);
      return dossier;
    },

    async listDossiers() {
      let names;
      try {
        names = await fs.readdir(dossierDir);
      } catch (err) {
        if (err.code === 'ENOENT') return []; // no company saved yet
        throw err;
      }
      const found = await Promise.all(
        names.filter((n) => n.endsWith('.json')).map((n) => readJson(path.join(dossierDir, n))),
      );
      return found.filter(Boolean).sort((a, b) => a.ticker.localeCompare(b.ticker));
    },
  };
}
