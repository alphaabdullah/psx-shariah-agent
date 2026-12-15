import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// While developing, the browser talks to Vite on port 5173 and Vite passes anything starting with
// /api through to the Express server. API_PORT must match the port the server is started on.
const apiPort = process.env.API_PORT || 5050;

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': `http://localhost:${apiPort}` },
  },
});
