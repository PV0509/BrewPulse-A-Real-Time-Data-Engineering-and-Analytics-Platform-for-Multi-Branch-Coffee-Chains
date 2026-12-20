import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// `npm run dev` proxies the API to the FastAPI liveboard (docker compose exposes it on :8050).
// `npm run build` writes into liveboard/static/dist, which FastAPI serves at "/".
export default defineConfig({
  plugins: [react()],
  build: { outDir: '../static/dist', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5173, proxy: { '/api': 'http://localhost:8050' } },
});
