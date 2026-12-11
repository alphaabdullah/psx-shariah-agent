// A store that keeps everything in memory. Used by the tests, and for a quick demo without MongoDB
// (start the server with STORE=memory). Data is lost when the server stops.
// It has exactly the same methods as the MongoDB store, so the rest of the app cannot tell them apart.

export function createMemoryStore() {
  let kmi = null;
  const dossiers = new Map();
  const copy = (v) => (v == null ? v : structuredClone(v));

  return {
    name: 'memory',
    async getKmi() {
      return copy(kmi);
    },
    async saveKmi(table) {
      kmi = copy({ ...table, savedAt: new Date().toISOString() });
      return copy(kmi);
    },
    async getDossier(ticker) {
      return copy(dossiers.get(ticker) ?? null);
    },
    async saveDossier(dossier) {
      dossiers.set(dossier.ticker, copy(dossier));
      return copy(dossier);
    },
    async listDossiers() {
      return [...dossiers.values()].map(copy).sort((a, b) => a.ticker.localeCompare(b.ticker));
    },
  };
}
