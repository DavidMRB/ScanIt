import { describe, expect, it, vi } from 'vitest';
import { fetchModels, parseModelsResponse } from '../src/modelsApi.js';
import { API, SCAN_ID, fakeBackend, jsonResponse, modelsBody } from './helpers.js';

describe('contrato de GET /models', () => {
  it('pide /scans/{id}/models sin cookies ni caché y devuelve storage_key y URL prefirmada', async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(await modelsBody()));
    const models = await fetchModels({ apiBaseUrl: API, scanId: SCAN_ID, fetchImpl });
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe(`${API}/scans/${SCAN_ID}/models`);
    expect(init).toMatchObject({ credentials: 'omit', cache: 'no-store' });

    const glb = models.artifacts.get('model.glb');
    expect(glb.storageKey).toBe(`scans/${SCAN_ID}/model.glb`);
    expect(glb.url).toMatch(/^https:\/\/signed\.example\//);
    expect(glb.expiresAt).toBeGreaterThan(Date.now());
    expect(glb.sizeBytes).toBeGreaterThan(0);
    expect(models.artifacts.get('result.json').storageKey).toBe(`scans/${SCAN_ID}/result.json`);
    expect(models.publicationStatus).toBe('PUBLISHED');
  });

  it('no acepta un escaneo sin publicar ni inventa una URL', async () => {
    for (const [status, code] of [
      ['NOT_PUBLISHED', 'NOT_PUBLISHED'],
      ['FAILED', 'PUBLICATION_FAILED'],
    ]) {
      const body = { ...(await modelsBody()), publication_status: status, publication_error: { error_code: 'R2_UPLOAD_FAILED', message: 'fallo' } };
      body.artifacts = body.artifacts.map(({ url, url_expires_at: expires, ...rest }) => rest);
      expect(() => parseModelsResponse(body)).toThrowError(expect.objectContaining({ code }));
    }
  });

  it('exige url y caducidad válidas en cada artefacto publicado', async () => {
    const body = await modelsBody();
    delete body.artifacts[0].url;
    expect(() => parseModelsResponse(body)).toThrowError(expect.objectContaining({ code: 'INVALID_MODELS_RESPONSE' }));
    const bad = await modelsBody();
    bad.artifacts[0].url_expires_at = 'ayer';
    expect(() => parseModelsResponse(bad)).toThrowError(expect.objectContaining({ code: 'INVALID_MODELS_RESPONSE' }));
    expect(() => parseModelsResponse({ scan_id: 'x' })).toThrowError(expect.objectContaining({ code: 'INVALID_MODELS_RESPONSE' }));
  });

  it('exige model.glb entre los artefactos', async () => {
    const body = await modelsBody();
    body.artifacts = body.artifacts.filter((a) => a.name !== 'model.glb');
    expect(() => parseModelsResponse(body)).toThrowError(expect.objectContaining({ code: 'INVALID_MODELS_RESPONSE' }));
  });

  it.each([
    [404, 'MODEL_NOT_READY', /todavía no tiene un modelo/],
    [404, 'SCAN_NOT_FOUND', /No existe ese escaneo/],
    [503, 'STORAGE_NOT_CONFIGURED', /no tiene el almacenamiento configurado/],
  ])('conserva el error_code del backend (%s %s)', async (status, errorCode, message) => {
    const { fetch } = fakeBackend({ modelsStatus: status, modelsBody: { error_code: errorCode, message: 'x' } });
    await expect(fetchModels({ apiBaseUrl: API, scanId: SCAN_ID, fetchImpl: fetch })).rejects.toMatchObject({ code: errorCode, status });
    await expect(fetchModels({ apiBaseUrl: API, scanId: SCAN_ID, fetchImpl: fetch })).rejects.toThrowError(message);
  });

  it('un fallo de red o de CORS es un error explícito', async () => {
    const fetchImpl = async () => {
      throw new TypeError('Failed to fetch');
    };
    await expect(fetchModels({ apiBaseUrl: API, scanId: SCAN_ID, fetchImpl })).rejects.toMatchObject({ code: 'BACKEND_UNREACHABLE' });
  });

  it('valida el identificador antes de construir la URL', async () => {
    const fetchImpl = vi.fn();
    await expect(fetchModels({ apiBaseUrl: API, scanId: '../etc', fetchImpl })).rejects.toMatchObject({ code: 'INVALID_SCAN_ID' });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});
