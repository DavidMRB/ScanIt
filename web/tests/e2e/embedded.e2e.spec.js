import { expect, test } from '@playwright/test';
import { API, SCAN_ID, mockBackend, paintedPixels, pixelDiff } from './support.js';

// Simula el entorno del WKWebView de la app iOS: pantalla de iPhone 14, táctil, la
// configuración inyectada por la app (`window.__SCANIT_CONFIG__`) y el handler
// `scanitViewer` con el que el visor avisa al código nativo.
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });

async function embeddedPage(page, options) {
  const calls = await mockBackend(page, options);
  await page.addInitScript(
    ({ api, scan }) => {
      window.__SCANIT_CONFIG__ = { apiBaseUrl: api, scanId: scan, embedded: true };
      window.__nativeMessages = [];
      window.webkit = { messageHandlers: { scanitViewer: { postMessage: (m) => window.__nativeMessages.push(m) } } };
    },
    { api: API, scan: SCAN_ID },
  );
  await page.goto('/');
  return calls;
}

/** Gestos táctiles reales (varios dedos) mediante el protocolo de Chrome. */
async function touch(page) {
  const cdp = await page.context().newCDPSession(page);
  const send = (type, points) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
  return {
    async drag(from, to, steps = 8) {
      await send('touchStart', [from]);
      for (let i = 1; i <= steps; i += 1) {
        await send('touchMove', [[from[0] + ((to[0] - from[0]) * i) / steps, from[1] + ((to[1] - from[1]) * i) / steps]]);
      }
      await send('touchEnd', []);
    },
    async pinch(center, startGap, endGap, steps = 8) {
      const points = (gap) => [[center[0] - gap / 2, center[1]], [center[0] + gap / 2, center[1]]];
      await send('touchStart', points(startGap));
      for (let i = 1; i <= steps; i += 1) await send('touchMove', points(startGap + ((endGap - startGap) * i) / steps));
      await send('touchEnd', []);
    },
    async doubleTap(point) {
      for (let i = 0; i < 2; i += 1) {
        await send('touchStart', [point]);
        await send('touchEnd', []);
        await page.waitForTimeout(60);
      }
    },
  };
}

const stageShot = async (page) => (await page.locator('[data-role="stage"]').screenshot()).toString('base64');

test('en modo embebido carga el escaneo inyectado por la app y avisa al código nativo', async ({ page }) => {
  const calls = await embeddedPage(page);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  // La app elige el escaneo: no hay formulario ni título, y el modelo ocupa la pantalla.
  await expect(page.locator('form[data-role="scan-form"]')).toBeHidden();
  await expect(page.locator('#app')).toHaveClass(/embedded/);
  expect((await paintedPixels(page)).painted).toBeGreaterThan(500);
  expect(calls.models).toBe(1);
  // Captura opcional para inspección visual: SCANIT_E2E_SCREENSHOT_EMBEDDED=/ruta/captura.png
  if (process.env.SCANIT_E2E_SCREENSHOT_EMBEDDED) await page.screenshot({ path: process.env.SCANIT_E2E_SCREENSHOT_EMBEDDED });

  const messages = await page.evaluate(() => window.__nativeMessages);
  expect(messages).toContainEqual({ type: 'ready' });
  const states = messages.filter((m) => m.type === 'state').map((m) => m.state);
  expect(states).toContain('loading');
  expect(states.at(-1)).toBe('loaded');
  expect(JSON.stringify(messages)).not.toMatch(/r2\.cloudflarestorage|X-Amz|https?:\/\//);
});

test('la hoja de información (estado de calibración) se despliega y se pliega', async ({ page }) => {
  await embeddedPage(page);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  const toggle = page.getByRole('button', { name: 'Información del modelo' });
  await expect(page.locator('[data-role="info"]')).toBeHidden();
  await toggle.tap();
  await expect(page.locator('[data-role="info"]')).toBeVisible();
  await expect(page.locator('[data-role="info"]')).toContainText('Estado de calibración');
  await expect(page.locator('[data-role="info"]')).toContainText('Escala por referencia');
  await toggle.tap();
  await expect(page.locator('[data-role="info"]')).toBeHidden();
});

test('un modelo sin escala muestra en la hoja que no está validado', async ({ page }) => {
  await embeddedPage(page, { glb: 'room-points.glb', result: 'result-unscaled.json' });
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  await page.getByRole('button', { name: 'Información del modelo' }).tap();
  await expect(page.locator('[data-role="notes"]')).toContainText('no están validadas');
  await expect(page.locator('[data-role="info"]')).toContainText('Sin escala');
});

test('gestos táctiles: un dedo gira, el pellizco hace zoom y el doble toque reencuadra', async ({ page }) => {
  await embeddedPage(page);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  await page.waitForTimeout(500);
  const gestures = await touch(page);
  const initial = await stageShot(page);

  await gestures.drag([120, 400], [280, 460]);
  await page.waitForTimeout(500);
  const rotated = await stageShot(page);
  expect(await pixelDiff(page, initial, rotated)).toBeGreaterThan(0.05);

  await gestures.pinch([195, 400], 60, 220);
  await page.waitForTimeout(500);
  const zoomed = await stageShot(page);
  expect(await pixelDiff(page, rotated, zoomed)).toBeGreaterThan(0.05);

  await gestures.doubleTap([195, 420]);
  await page.waitForTimeout(700);
  const reframed = await stageShot(page);
  expect(await pixelDiff(page, initial, reframed)).toBeLessThan(0.02); // vuelve a la vista inicial
});

test('el visor no desplaza ni amplía la página con los gestos', async ({ page }) => {
  await embeddedPage(page);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  const gestures = await touch(page);
  await gestures.drag([120, 300], [120, 100]);
  await gestures.pinch([195, 400], 60, 250);
  const page2 = await page.evaluate(() => ({ x: window.scrollX, y: window.scrollY, scale: window.visualViewport.scale }));
  expect(page2).toEqual({ x: 0, y: 0, scale: 1 });
  await expect(page.locator('canvas')).toHaveCSS('touch-action', 'none');
});
