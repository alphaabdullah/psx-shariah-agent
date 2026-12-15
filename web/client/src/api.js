// Every call to the Express server goes through this one file.
async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, options);
  if (res.status === 204) return null;
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* not JSON */
  }
  if (!res.ok) throw new Error(data?.error || `Request failed (${res.status})`);
  return data;
}

const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const api = {
  health: () => request('/health'),
  getKmi: () => request('/kmi'),
  previewKmi: (form) => request('/kmi/preview', { method: 'POST', body: form }),
  saveKmi: (table) => request('/kmi', json('PUT', { table })),
  extractReport: (form) => request('/reports/extract', { method: 'POST', body: form }),
  reExtract: (uploadId, prefer) => request(`/reports/${uploadId}/extract`, json('POST', { prefer })),
  findPages: (uploadId) => request(`/reports/${uploadId}/find`, json('POST', {})),
  ocrPages: (uploadId, pages, prefer) => request(`/reports/${uploadId}/ocr`, json('POST', { pages, prefer })),
  listDossiers: () => request('/dossiers'),
  getDossier: (t) => request(`/dossiers/${t}`),
  saveDocument: (t, body) => request(`/dossiers/${t}/documents`, json('POST', body)),
  deleteDocument: (t, id) => request(`/dossiers/${t}/documents/${id}`, { method: 'DELETE' }),
  savePosition: (t, shares, avgPrice) => request(`/dossiers/${t}/position`, json('PUT', { shares, avgPrice })),
  assess: (t, body) => request(`/dossiers/${t}/assess`, json('POST', body)),
  livePrice: (t) => request(`/price/${t}`),
};
