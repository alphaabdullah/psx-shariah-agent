// Small helpers shared by the routes.
export class HttpError extends Error {
  constructor(status, message, details) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

/** Keeps the last few uploaded documents' text in memory so changing an option (standalone vs consolidated)
 *  does not need the file to be uploaded and read again. Cleared when the server restarts. */
export function createUploadCache(limit = 5) {
  const map = new Map();
  return {
    set(id, value) {
      map.set(id, value);
      while (map.size > limit) map.delete(map.keys().next().value);
    },
    get: (id) => map.get(id) ?? null,
  };
}
