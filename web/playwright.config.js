import { defineConfig } from '@playwright/test';

/**
 * E2E con un Chromium real (WebGL por software con SwiftShader si no hay GPU).
 * El backend y el bucket se simulan con `page.route`: no se usa ninguna
 * credencial ni se contacta con R2. Se construye el visor apuntando a un
 * backend ficticio (`http://backend.test:8000`) y se sirve con `vite preview`.
 *
 *   npx playwright install chromium
 *   npm run test:e2e
 */
export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 60_000,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:4173',
    viewport: { width: 1100, height: 700 },
    launchOptions: {
      args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
    },
  },
  webServer: {
    command: 'VITE_SCANIT_API_BASE_URL=http://backend.test:8000 npx vite build && npx vite preview',
    url: 'http://127.0.0.1:4173',
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
