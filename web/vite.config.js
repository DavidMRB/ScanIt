import { defineConfig } from 'vite';

// `base: './'` permite servir el visor desde cualquier ruta (o desde un WKWebView local).
export default defineConfig({
  base: './',
  // Three.js pesa ~650 kB minificado: el aviso de 500 kB no aporta nada en este visor.
  build: { target: 'es2022', sourcemap: false, chunkSizeWarningLimit: 900 },
  server: { host: '127.0.0.1', port: 5173, strictPort: true },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.js'],
    exclude: ['tests/e2e/**'],
  },
});
