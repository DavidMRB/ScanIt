import { describe, expect, it } from 'vitest';
import { ArtifactSession } from '../src/artifactSession.js';
import { downloadArtifact } from '../src/assetLoader.js';
import { fetchModels } from '../src/modelsApi.js';
import { API, SCAN_ID, fakeBackend, fixture, fixtureBytes } from './helpers.js';

const sessionFor = (backend) =>
  new ArtifactSession({ fetchModels: () => fetchModels({ apiBaseUrl: API, scanId: SCAN_ID, fetchImpl: backend.fetch }) });

describe('descarga con URL prefirmada', () => {
  it('descarga model.glb con la URL del contrato, sin cookies ni caché, y verifica su huella', async () => {
    const backend = fakeBackend();
    const progress = [];
    const { bytes, artifact } = await downloadArtifact(sessionFor(backend), 'model.glb', {
      fetchImpl: backend.fetch,
      onProgress: (f) => progress.push(f),
    });
    expect(Array.from(bytes)).toEqual(Array.from(fixtureBytes('room-mesh.glb')));
    expect(artifact.storageKey).toBe(`scans/${SCAN_ID}/model.glb`);
    expect(backend.calls.models).toBe(1);
    expect(backend.calls.storage).toHaveLength(1);
    expect(backend.calls.storage[0].url).toContain('X-Amz-Signature=gen1');
    expect(backend.calls.storage[0].init).toMatchObject({ credentials: 'omit', cache: 'no-store' });
    expect(progress.at(-1)).toBe(1);
  });

  it('si la URL caducó (403) pide URLs nuevas al backend y reintenta una vez', async () => {
    const backend = fakeBackend({
      storage: (url, generation) => (generation === 1 ? new Response('expired', { status: 403 }) : new Response(fixture('room-mesh.glb'))),
    });
    const { bytes } = await downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch });
    expect(bytes.length).toBe(fixtureBytes('room-mesh.glb').length);
    expect(backend.calls.models).toBe(2); // /models se consultó de nuevo
    expect(backend.calls.storage.map((c) => /gen(\d)/.exec(c.url)[1])).toEqual(['1', '2']); // URL vieja, luego fresca
  });

  it('un fallo de red en la primera descarga (p. ej. 403 sin cabeceras CORS) también renueva', async () => {
    const backend = fakeBackend({
      storage: (url, generation) => {
        if (generation === 1) throw new TypeError('Failed to fetch');
        return new Response(fixture('room-mesh.glb'));
      },
    });
    await downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch });
    expect(backend.calls.models).toBe(2);
  });

  it('si tras renovar sigue denegado, falla de forma explícita sin reintentar sin fin', async () => {
    const backend = fakeBackend({ storage: () => new Response('no', { status: 403 }) });
    await expect(downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch })).rejects.toMatchObject({
      code: 'DOWNLOAD_DENIED',
      status: 403,
    });
    expect(backend.calls.models).toBe(2);
    expect(backend.calls.storage).toHaveLength(2);
  });

  it('un error de servidor no se confunde con una caducidad', async () => {
    const backend = fakeBackend({ storage: () => new Response('boom', { status: 500 }) });
    await expect(downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch })).rejects.toMatchObject({
      code: 'DOWNLOAD_FAILED',
      status: 500,
    });
    expect(backend.calls.models).toBe(1);
  });

  it('detecta un archivo truncado o alterado', async () => {
    const truncated = fixtureBytes('room-mesh.glb').slice(0, 100);
    const backend = fakeBackend({ storage: () => new Response(truncated) });
    await expect(downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch })).rejects.toMatchObject({
      code: 'INTEGRITY_FAILED',
    });
    const tampered = fixtureBytes('room-mesh.glb').slice();
    tampered[tampered.length - 1] ^= 0xff;
    const other = fakeBackend({ storage: () => new Response(tampered) });
    await expect(downloadArtifact(sessionFor(other), 'model.glb', { fetchImpl: other.fetch })).rejects.toMatchObject({
      code: 'INTEGRITY_FAILED',
    });
  });

  it('los errores no incluyen la URL prefirmada', async () => {
    const backend = fakeBackend({ storage: () => new Response('no', { status: 403 }) });
    const error = await downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch }).catch((e) => e);
    expect(`${error.message} ${JSON.stringify(error)}`).not.toMatch(/signed\.example|X-Amz|https?:\/\//);
  });

  it('una cancelación se propaga como cancelación, no como error de descarga', async () => {
    const backend = fakeBackend({
      storage: () => {
        throw new DOMException('abort', 'AbortError');
      },
    });
    const controller = new AbortController();
    controller.abort();
    await expect(
      downloadArtifact(sessionFor(backend), 'model.glb', { fetchImpl: backend.fetch, signal: controller.signal }),
    ).rejects.toMatchObject({ name: 'AbortError' });
  });
});
