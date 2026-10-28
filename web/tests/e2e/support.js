import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

export const API = 'http://backend.test:8000';
export const SIGNED = 'https://acct0123.r2.cloudflarestorage.com/scanit-private/';
export const SCAN_ID = 'scan-0123456789ab';
export const ORIGIN = 'http://127.0.0.1:4173';
export const fixture = (name) => readFileSync(join(process.cwd(), 'tests', 'fixtures', name));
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
export async function mockBackend(page, { glb = 'room-mesh.glb', result = 'result-validated.json', expireFirst = false } = {}) {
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
export async function paintedPixels(page) {
  const png = await page.locator('[data-role="stage"]').screenshot();
  return page.evaluate(async (b64) => {
    const element = new Image();
    element.src = `data:image/png;base64,${b64}`;
    await element.decode();
    const image = await createImageBitmap(element);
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


/** Fracción de píxeles distintos entre dos capturas PNG (base64) de la vista 3D. */
export function pixelDiff(page, a, b) {
  return page.evaluate(async ([x, y]) => {
    const load = async (b64) => {
      const element = new Image();
      element.src = `data:image/png;base64,${b64}`;
      await element.decode();
      const bitmap = await createImageBitmap(element);
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
      const context = canvas.getContext('2d');
      context.drawImage(bitmap, 0, 0);
      return context.getImageData(0, 0, bitmap.width, bitmap.height).data;
    };
    const [p, q] = [await load(x), await load(y)];
    let different = 0;
    for (let i = 0; i < p.length; i += 4) {
      if (Math.abs(p[i] - q[i]) + Math.abs(p[i + 1] - q[i + 1]) + Math.abs(p[i + 2] - q[i + 2]) > 12) different += 1;
    }
    return different / (p.length / 4);
  }, [a, b]);
}
