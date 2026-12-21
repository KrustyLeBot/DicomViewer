import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vite';

// Path the app is served under. Empty at the root (default); set it when a
// reverse proxy serves the app under a sub-path and strips the prefix.
const raw = (process.env.BASE_PATH ?? '').trim().replace(/\/+$/, '');
const base = !raw || raw === '/' ? '/' : `${raw.startsWith('/') ? raw : `/${raw}`}/`;

export default defineConfig({
  base,
  plugins: [svelte()],
  worker: { format: 'es' },
  build: { target: 'es2022', chunkSizeWarningLimit: 1500 },
  // Pre-bundle the CommonJS codec glue so dev and build load it the same way.
  optimizeDeps: { include: ['@cornerstonejs/codec-openjpeg/decodewasmjs', '@cornerstonejs/codec-charls/decodewasmjs'] },
});
