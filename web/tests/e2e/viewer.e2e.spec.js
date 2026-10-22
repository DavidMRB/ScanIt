import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';

const API = 'http://backend.test:8000';
const SIGNED = 'https://signed.example/bucket/';
const SCAN_ID = 'scan-0123456789ab';
const ORIGIN = 'http://127.0.0.1:4173';
const fixture = (name) => readFileSync(join(process.cwd(), 'tests', 'fixtures', name));
const sha = (buffer) => createHash('sha256').update(buffer).digest('hex');
const cors = { 'access-control-allow-origin': ORIGIN };

function modelsBody(glb, result, generation) {
  const expires = new Date(Date.now() + 900_000).toISOString();
  const artifact = (name, kind, contentType, buffer) => ({
    name, kind, content_type: contentType, local_path: `jobs/job-1/output/${name}`,
    storage_key: `scans/${SCAN_ID}/${name}`, size_bytes: buffer.length, sha256: sha(buffer),
    url: `${SIGNED}scans/${SCAN_ID}/${name}?X-Amz-Signature=gen${generation}`, url_expires_at: expires,
  });
  return {
    scan_id: SCAN_ID, publication_status: 'PUBLISHED', job_id: 'job-1', publication_error: null,
    artifacts: [artifact('model.glb', 'model', 'model/gltf-binary', glb), artifact('result.json', 'result', 'application/json', result)],
  };
}

/** Simula el backend (`GET /models`) y el bucket (URLs prefirmadas). `expireFirst` hace caducar la primera URL. */
async function mockBackend(page, { glb = 'room-mesh.glb', result = 'result-validated.json', expireFirst = false } = {}) {
  const calls = { models: 0, storage: [] };
  await page.route(`${API}/**`, async (route) => {
    calls.models += 1;
    await route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'application/json' },
      body: JSON.stringify(modelsBody(fixture(glb), fixture(result), calls.models)) });
  });
  await page.route(`${SIGNED}**`, async (route) => {
    const url = route.request().url();
    calls.storage.push(url);
    if (expireFirst && url.includes('gen1')) {
      return route.fulfill({ status: 403, headers: cors, body: 'expired' });
    }
    const buffer = url.includes('model.glb') ? fixture(glb) : fixture(result);
    return route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'application/octet-stream' }, body: buffer });
  });
  return calls;
}

/** Píxeles de la vista 3D distintos del color de fondo: mide si el modelo se dibuja de verdad. */
async function paintedPixels(page) {
  const png = await page.locator('[data-role="stage"]').screenshot();
  return page.evaluate(async (b64) => {
    const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob());
    const canvas = new OffscreenCanvas(image.width, image.height);
    const context = canvas.getContext('2d');
    context.drawImage(image, 0, 0);
    const { data } = context.getImageData(0, 0, image.width, image.height);
    let painted = 0;
    for (let i = 0; i < data.length; i += 4) {
      if (Math.abs(data[i] - 0x14) + Math.abs(data[i + 1] - 0x18) + Math.abs(data[i + 2] - 0x1f) > 30) painted += 1;
    }
    return { painted, total: data.length / 4, png: b64.length };
  }, png.toString('base64'));
}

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
  expect(leaked.html).not.toMatch(/signed\.example|X-Amz/);
  expect(logs.join('\n')).not.toMatch(/signed\.example|X-Amz/);
});
