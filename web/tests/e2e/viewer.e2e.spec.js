import { expect, test } from '@playwright/test';
import { API, SCAN_ID, SIGNED, mockBackend, paintedPixels } from './support.js';

const cors = { 'access-control-allow-origin': 'http://127.0.0.1:4173' };

test('renderiza el modelo con WebGL real y muestra su estado', async ({ page }) => {
  const calls = await mockBackend(page);
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  await expect(page.locator('[data-role="status"]')).toHaveText('Modelo cargado.');
  await expect(page.locator('[data-role="info"]')).toContainText('malla (12 triángulos)');
  await expect(page.locator('[data-role="info"]')).toContainText('Escala por referencia');

  const { painted, total } = await paintedPixels(page);
  expect(painted / total).toBeGreaterThan(0.02); // el modelo ocupa parte de la vista
  // Captura opcional para inspección visual: SCANIT_E2E_SCREENSHOT=/ruta/captura.png
  if (process.env.SCANIT_E2E_SCREENSHOT) await page.screenshot({ path: process.env.SCANIT_E2E_SCREENSHOT });
  expect(calls.models).toBe(1);
  expect(calls.storage.every((u) => u.startsWith(SIGNED))).toBe(true);
});

test('rotar, hacer zoom y desplazar cambian la vista; reencuadrar la restaura', async ({ page }) => {
  await mockBackend(page);
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  const stage = page.locator('[data-role="stage"]');
  const box = await stage.boundingBox();
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  const frame = async () => (await stage.screenshot()).toString('base64');

  const initial = await frame();
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx + 160, cy + 40, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(400);
  const rotated = await frame();
  expect(rotated).not.toBe(initial);

  await page.mouse.wheel(0, -400);
  await page.waitForTimeout(400);
  const zoomed = await frame();
  expect(zoomed).not.toBe(rotated);

  await page.mouse.move(cx, cy);
  await page.mouse.down({ button: 'right' });
  await page.mouse.move(cx + 120, cy - 60, { steps: 8 });
  await page.mouse.up({ button: 'right' });
  await page.waitForTimeout(400);
  const panned = await frame();
  expect(panned).not.toBe(zoomed);

  await page.getByRole('button', { name: 'Reencuadrar' }).click();
  await page.waitForTimeout(600);
  expect((await paintedPixels(page)).painted).toBeGreaterThan(0);
});

test('muestra una nube de puntos sin escala como no validada', async ({ page }) => {
  await mockBackend(page, { glb: 'room-points.glb', result: 'result-unscaled.json' });
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  await expect(page.locator('[data-role="info"]')).toContainText('nube de puntos');
  await expect(page.locator('[data-role="notes"]')).toContainText('no están validadas');
  await expect(page.locator('[data-role="notes"]')).toContainText('unidades arbitrarias');
  expect((await paintedPixels(page)).painted).toBeGreaterThan(50);
});

test('si la URL prefirmada caduca, el visor pide otra al backend y carga igualmente', async ({ page }) => {
  const calls = await mockBackend(page, { expireFirst: true });
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  expect(calls.models).toBe(2);
  expect(calls.storage[0]).toContain('gen1');
  expect(calls.storage.at(-1)).toContain('gen2');
});

test('muestra un error explícito si el modelo no está disponible', async ({ page }) => {
  await page.route(`${API}/**`, (route) =>
    route.fulfill({ status: 404, headers: { ...cors, 'content-type': 'application/json' },
      body: JSON.stringify({ error_code: 'MODEL_NOT_READY', message: 'x' }) }));
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'error');
  await expect(page.locator('[role="alert"]')).toContainText('todavía no tiene un modelo procesado');
});

test('la página no filtra las URLs prefirmadas ni usa almacenamiento persistente', async ({ page }) => {
  await mockBackend(page);
  const logs = [];
  page.on('console', (message) => logs.push(message.text()));
  await page.goto(`/?scan=${SCAN_ID}`);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  const leaked = await page.evaluate(() => ({
    local: JSON.stringify({ ...localStorage }),
    session: JSON.stringify({ ...sessionStorage }),
    cookie: document.cookie,
    html: document.body.innerText + document.body.innerHTML,
  }));
  expect(leaked.local).toBe('{}');
  expect(leaked.session).toBe('{}');
  expect(leaked.cookie).toBe('');
  expect(leaked.html).not.toMatch(/r2\.cloudflarestorage|X-Amz/);
  expect(logs.join('\n')).not.toMatch(/r2\.cloudflarestorage|X-Amz/);
});
