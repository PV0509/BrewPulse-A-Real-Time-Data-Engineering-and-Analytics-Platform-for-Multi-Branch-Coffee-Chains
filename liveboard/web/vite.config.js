import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// `npm run dev` proxies the API to the FastAPI liveboard (docker compose exposes it on :8050).
// `npm run build` writes the website into liveboard/static/dist, which FastAPI serves at "/", and the
// Telegram order page (mini.html) into liveboard/static/mini. They are two builds so that the public
// page never carries the website's code.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  publicDir: mode === 'mini' ? false : 'public',
  build: mode === 'mini'
    ? { outDir: '../static/mini', emptyOutDir: true, rollupOptions: { input: 'mini.html' } }
    : { outDir: '../static/dist', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5173, proxy: { '/api': 'http://localhost:8050' } },
}));
