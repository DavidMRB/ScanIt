import { readFileSync } from 'node:fs';
import { vi } from 'vitest';
import { join } from 'node:path';

export const fixture = (name) => readFileSync(join(process.cwd(), 'tests', 'fixtures', name));
export const fixtureBytes = (name) => new Uint8Array(fixture(name));

export async function sha256Hex(bytes) {
  const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export const SCAN_ID = 'scan-0123456789ab';
export const API = 'http://backend.test:8000';
export const SIGNED_PREFIX = 'https://signed.example/bucket/';

/** Respuesta `GET /models` como la construye el backend (publicado, con URLs prefirmadas). */
export async function modelsBody({ glb = 'room-mesh.glb', result = 'result-validated.json', generation = 1, expiresAt, now = Date.now() } = {}) {
  const glbBytes = fixtureBytes(glb);
  const resultBytes = fixtureBytes(result);
  const expires = new Date(expiresAt ?? now + 900_000).toISOString();
  return {
    scan_id: SCAN_ID,
    publication_status: 'PUBLISHED',
    job_id: 'job-1',
    publication_error: null,
    artifacts: [
      {
        name: 'model.glb', kind: 'model', content_type: 'model/gltf-binary', local_path: 'jobs/job-1/output/model.glb',
        storage_key: `scans/${SCAN_ID}/model.glb`, size_bytes: glbBytes.length, sha256: await sha256Hex(glbBytes),
        url: `${SIGNED_PREFIX}scans/${SCAN_ID}/model.glb?X-Amz-Signature=gen${generation}`, url_expires_at: expires,
      },
      {
        name: 'result.json', kind: 'result', content_type: 'application/json', local_path: 'jobs/job-1/output/result.json',
        storage_key: `scans/${SCAN_ID}/result.json`, size_bytes: resultBytes.length, sha256: await sha256Hex(resultBytes),
        url: `${SIGNED_PREFIX}scans/${SCAN_ID}/result.json?X-Amz-Signature=gen${generation}`, url_expires_at: expires,
      },
    ],
  };
}

export const jsonResponse = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

/**
 * `fetch` falso: atiende `/models` del backend y las URLs prefirmadas.
 * `storage(url, generation)` decide la respuesta del almacenamiento.
 */
export function fakeBackend({ glb = 'room-mesh.glb', result = 'result-validated.json', storage, modelsStatus = 200, modelsBody: override } = {}) {
  const calls = { models: 0, storage: [] };
  const impl = async (input, init = {}) => {
    const url = String(input);
    if (url.startsWith(`${API}/scans/`) && url.endsWith('/models')) {
      calls.models += 1;
      if (override) return jsonResponse(override, modelsStatus);
      return jsonResponse(await modelsBody({ glb, result, generation: calls.models }), modelsStatus);
    }
    calls.storage.push({ url, init });
    const generation = Number(/gen(\d+)/.exec(url)?.[1] ?? 0);
    if (storage) return storage(url, generation, calls);
    const name = url.includes('model.glb') ? glb : result;
    return new Response(fixture(name), { status: 200 });
  };
  return { fetch: impl, calls };
}

/** Renderer falso: jsdom no tiene WebGL. Lo demás (escena, cámara, controles) es Three.js real. */
export function fakeRenderer() {
  const domElement = document.createElement('canvas');
  // jsdom no implementa la captura de puntero que usa OrbitControls.
  domElement.setPointerCapture = () => {};
  domElement.releasePointerCapture = () => {};
  domElement.hasPointerCapture = () => false;
  return {
    domElement,
    setSize: vi.fn(),
    setPixelRatio: vi.fn(),
    render: vi.fn(),
    setAnimationLoop: vi.fn(),
    dispose: vi.fn(),
  };
}
