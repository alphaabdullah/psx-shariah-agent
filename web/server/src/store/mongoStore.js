// The real store: saves to MongoDB through Mongoose. Same methods as the memory store.
import { KmiList } from '../models/KmiList.js';
import { Dossier } from '../models/Dossier.js';

const clean = (doc) => {
  if (!doc) return null;
  const { _id, createdAt, updatedAt, ...rest } = doc;
  return rest;
};

export function createMongoStore() {
  return {
    name: 'mongo',
    async getKmi() {
      const doc = await KmiList.findById('latest').lean();
      if (!doc) return null;
      const { _id, ...rest } = doc;
      return rest;
    },
    async saveKmi(table) {
      const payload = { meta: table.meta, rows: table.rows, kmi30: table.kmi30 ?? [], savedAt: new Date().toISOString() };
      const doc = await KmiList.findByIdAndUpdate('latest', { $set: payload }, { upsert: true, new: true, setDefaultsOnInsert: true }).lean();
      const { _id, ...rest } = doc;
      return rest;
    },
    async getDossier(ticker) {
      return clean(await Dossier.findOne({ ticker }).lean());
    },
    async saveDossier(dossier) {
      const { ticker, documents, position, notes } = dossier;
      const doc = await Dossier.findOneAndUpdate(
        { ticker },
        { $set: { documents, position, notes: notes ?? [] } },
        { upsert: true, new: true, setDefaultsOnInsert: true },
      ).lean();
      return clean(doc);
    },
    async listDossiers() {
      const docs = await Dossier.find({}).sort({ ticker: 1 }).lean();
      return docs.map(clean);
    },
  };
}
