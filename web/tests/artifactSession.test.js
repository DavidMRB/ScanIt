import { describe, expect, it, vi } from 'vitest';
import { ArtifactSession } from '../src/artifactSession.js';
import { parseModelsResponse } from '../src/modelsApi.js';
import { SCAN_ID, modelsBody } from './helpers.js';

function sessionWithClock() {
  const clock = { now: 1_000_000 };
  let generation = 0;
  const fetchModels = vi.fn(async () => {
    generation += 1;
    return parseModelsResponse(await modelsBody({ generation, now: clock.now, expiresAt: clock.now + 900_000 }));
  });
  return { clock, fetchModels, session: new ArtifactSession({ fetchModels, now: () => clock.now, skewMs: 30_000 }) };
}

describe('renovación de URLs prefirmadas', () => {
  it('pide URLs la primera vez y reutiliza las vigentes', async () => {
    const { session, fetchModels } = sessionWithClock();
    const first = await session.getArtifact('model.glb');
    const second = await session.getArtifact('result.json');
    expect(fetchModels).toHaveBeenCalledTimes(1);
    expect(first.url).toContain('gen1');
    expect(second.url).toContain('gen1');
  });

  it('renueva las URLs cuando están dentro del margen de caducidad', async () => {
    const { session, clock, fetchModels } = sessionWithClock();
    await session.getArtifact('model.glb');
    clock.now += 900_000 - 29_000; // faltan 29 s (< margen de 30 s)
    const renewed = await session.getArtifact('model.glb');
    expect(fetchModels).toHaveBeenCalledTimes(2);
    expect(renewed.url).toContain('gen2');
  });

  it('renueva cuando caducaron del todo', async () => {
    const { session, clock } = sessionWithClock();
    await session.getArtifact('model.glb');
    clock.now += 3_600_000;
    expect((await session.getArtifact('model.glb')).url).toContain('gen2');
  });

  it('forceRefresh pide URLs nuevas aunque sigan vigentes', async () => {
    const { session } = sessionWithClock();
    await session.getArtifact('model.glb');
    expect((await session.getArtifact('model.glb', { forceRefresh: true })).url).toContain('gen2');
  });

  it('varias renovaciones simultáneas comparten una sola petición al backend', async () => {
    const { session, fetchModels } = sessionWithClock();
    await Promise.all([session.getArtifact('model.glb'), session.getArtifact('result.json'), session.refresh()]);
    expect(fetchModels).toHaveBeenCalledTimes(1);
    expect(session.requestCount).toBe(1);
  });

  it('un artefacto que el backend no publica es un error explícito', async () => {
    const { session } = sessionWithClock();
    await expect(session.getArtifact('otro.bin')).rejects.toMatchObject({ code: 'ARTIFACT_NOT_FOUND' });
  });

  it('propaga el error del backend y permite reintentar después', async () => {
    let fail = true;
    const fetchModels = vi.fn(async () => {
      if (fail) throw Object.assign(new Error('x'), { code: 'BACKEND_UNREACHABLE' });
      return parseModelsResponse(await modelsBody());
    });
    const session = new ArtifactSession({ fetchModels });
    await expect(session.getArtifact('model.glb')).rejects.toMatchObject({ code: 'BACKEND_UNREACHABLE' });
    fail = false;
    expect((await session.getArtifact('model.glb')).storageKey).toBe(`scans/${SCAN_ID}/model.glb`);
  });

  it('no persiste las URLs en ningún almacenamiento del navegador', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    const cookie = vi.spyOn(document, 'cookie', 'set');
    const { session } = sessionWithClock();
    await session.getArtifact('model.glb');
    expect(setItem).not.toHaveBeenCalled();
    expect(cookie).not.toHaveBeenCalled();
  });
});
