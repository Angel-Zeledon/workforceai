import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'node:fs';
import path from 'node:path';

/**
 * Vite config. Dev server proxies /api and /ws to the FastAPI backend so the
 * frontend can assume same-origin (no CORS headaches locally).
 *
 * In production the UI is a static build served by nginx; the API lives behind
 * the same origin via reverse proxy (see docker/docker-compose.prod.yml).
 */
/**
 * Stamps the service worker with a build id so every build gets its own
 * caches and the old ones are deleted when the new worker activates.
 * (`SW_VERSION` can pin it, e.g. to the git sha, for reproducible builds.)
 */
function serviceWorkerVersion(): Plugin {
  return {
    name: 'mymlflow-sw-version',
    apply: 'build',
    closeBundle() {
      const file = path.resolve(__dirname, 'dist/sw.js');
      if (!fs.existsSync(file)) return;
      const version = (process.env.SW_VERSION ?? Date.now().toString(36)).replace(/[^\w.-]/g, '');
      fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace('__SW_VERSION__', version));
    },
  };
}

export default defineConfig({
  plugins: [react(), serviceWorkerVersion()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  server: {
    // PyCaret owns the 30xx/80xx +20 block locally (resumly: 3000/8000,
    // halani: 3011/8005, pycaret: 3020/8020) so all three projects can
    // run side-by-side without `kill -9`. See repo README for the map.
    port: 3020,
    proxy: {
      // ws:true is required so the dev server forwards the WebSocket
      // upgrade for /api/v1/runs/:id/events/ws — without it the upgrade
      // 404s, the EventStream shows "closed · 0 events", and the user
      // never sees the live engine event log even though the run is
      // emitting events fine to the DB.
      '/api': { target: 'http://127.0.0.1:8021', changeOrigin: true, ws: true },
      '/ws': { target: 'ws://127.0.0.1:8021', ws: true, changeOrigin: true },
      '/llm': { target: 'http://127.0.0.1:8021', changeOrigin: true },
      '/healthz': { target: 'http://127.0.0.1:8021', changeOrigin: true },
      // Public share pages rendered by the API.
      '^/s/.*': { target: 'http://127.0.0.1:8021', changeOrigin: true },
      '^/f/.*': { target: 'http://127.0.0.1:8021', changeOrigin: true },
      '^/c/.*': { target: 'http://127.0.0.1:8021', changeOrigin: true },
      '^/embed/.*': { target: 'http://127.0.0.1:8021', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
    target: 'es2022',
    rollupOptions: {
      output: {
        // Stable, long-cached vendor chunks for the code every page shares.
        // Plotly is deliberately NOT listed: it stays in its own lazy chunk.
        manualChunks(id: string) {
          if (!id.includes('node_modules')) return undefined;
          if (/node_modules\/(react|react-dom|scheduler|react-router|react-router-dom|@remix-run)\//.test(id)) {
            return 'vendor-react';
          }
          if (/node_modules\/(i18next|react-i18next|i18next-browser-languagedetector)\//.test(id)) {
            return 'vendor-i18n';
          }
          return undefined;
        },
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts', './src/i18n/testSetup.ts'],
    css: false,
  },
});
