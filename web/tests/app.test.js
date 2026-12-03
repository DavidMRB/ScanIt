import { afterEach, describe, expect, it, vi } from 'vitest';
import { ViewerApp } from '../src/app.js';
import { describeResult } from '../src/metadata.js';
import { ModelViewer } from '../src/viewer.js';
import { API, SCAN_ID, fakeBackend, fakeRenderer, fixture, fixtureBytes } from './helpers.js';

const apps = [];
afterEach(() => {
  apps.splice(0).forEach((app) => app.dispose());
  document.body.replaceChildren();
});

function mount(backend, { scanId = null } = {}) {
  const root = document.createElement('div');
  document.body.append(root);
  const app = new ViewerApp({
    root,
    config: { apiBaseUrl: API, scanId },
    fetchImpl: backend.fetch,
    createViewer: (stage) => new ModelViewer(stage, { createRenderer: fakeRenderer }),
  });
  apps.push(app);
  const text = (role) => root.querySelector(`[data-role="${role}"]`).textContent;
  const state = () => root.querySelector('[data-role="status"]').dataset.state;
  return { app, root, text, state };
}

describe('visor: flujo /models → URL prefirmada → GLB', () => {
  it('arranca en reposo con la interfaz mínima', () => {
    const { root, state, text } = mount(fakeBackend());
    expect(state()).toBe('idle');
    expect(text('status')).toMatch(/identificador de un escaneo publicado/);
    expect(root.querySelector('[data-role="stage"] canvas')).not.toBeNull();
    expect(root.querySelector('[data-role="frame"]')).not.toBeNull();
  });

  it('pasa por cargando y termina cargado, mostrando qué modelo es', async () => {
    const backend = fakeBackend();
    const { app, state, text } = mount(backend);
    const seen = [];
    const observer = new MutationObserver(() => seen.push(state()));
    observer.observe(document.body, { attributes: true, subtree: true, childList: true, characterData: true });

    await app.load(SCAN_ID);
    observer.disconnect();

    expect(seen).toContain('loading');
    expect(state()).toBe('loaded');
    expect(text('status')).toBe('Modelo cargado.');
    expect(text('info')).toContain(SCAN_ID);
    expect(text('info')).toContain('model.glb');
    expect(text('info')).toMatch(/malla \(12 triángulos\)/);
    expect(app.viewer.stats).toMatchObject({ primitive: 'mesh', triangles: 12 });
    // /models una vez; el modelo y los metadatos se bajan con las URLs prefirmadas del contrato.
    expect(backend.calls.models).toBe(1);
    expect(backend.calls.storage.map((c) => c.url.includes('model.glb'))).toEqual([true, false]);
    expect(backend.calls.storage.every((c) => c.url.startsWith('https://signed.example/'))).toBe(true);
  });

  it('con estructura y detalle ofrece el interruptor y por defecto muestra solo la estructura', async () => {
    const { app, root, text } = mount(fakeBackend({ glb: 'room-layers.glb' }));
    const group = root.querySelector('[data-role="layers"]');
    expect(group.hidden).toBe(true);
    await app.load(SCAN_ID);
    expect(group.hidden).toBe(false);
    const pressed = () => ['structure', 'detail', 'both'].filter(
      (name) => root.querySelector(`[data-role="layer-${name}"]`).getAttribute('aria-pressed') === 'true');
    expect(pressed()).toEqual(['structure']);
    expect(text('info')).toMatch(/malla \(12 triángulos\)/);

    root.querySelector('[data-role="layer-both"]').click();
    expect(pressed()).toEqual(['both']);
    expect(app.viewer.layerView).toBe('both');
    expect(text('info')).toMatch(/malla \(24 triángulos\)/);       // la fila "Contenido" sigue a la vista

    root.querySelector('[data-role="layer-detail"]').click();
    expect(pressed()).toEqual(['detail']);
    expect(app.viewer.layers.structure.visible).toBe(false);
  });

  it('un modelo de una sola capa no muestra el interruptor, y cargar otro lo oculta', async () => {
    const backend = fakeBackend({ glb: 'room-layers.glb' });
    const { app, root } = mount(backend);
    const group = root.querySelector('[data-role="layers"]');
    await app.load(SCAN_ID);
    expect(group.hidden).toBe(false);
    const single = fakeBackend();
    app.fetchImpl = single.fetch;
    await app.load(SCAN_ID);
    expect(group.hidden).toBe(true);
  });

  it('muestra el método de reconstrucción y el estado de calibración (modelo validado)', async () => {
    const { app, text, root } = mount(fakeBackend());
    await app.load(SCAN_ID);
    expect(text('info')).toContain('COLMAP');
    expect(text('info')).toContain('Estado de calibración');
    expect(text('info')).toContain('VALIDATED');
    expect(text('info')).toContain('Escala por referencia');
    expect(root.querySelector('[data-role="info"]').dataset.metric).toBe('validated');
    expect(text('notes')).toBe('');
  });

  it('un modelo sin escala se ve igual, pero se indica que no está validado y que las unidades son arbitrarias', async () => {
    const { app, text, state, root } = mount(fakeBackend({ glb: 'room-points.glb', result: 'result-unscaled.json' }));
    await app.load(SCAN_ID);
    expect(state()).toBe('loaded');
    expect(text('info')).toMatch(/nube de puntos \(2\.?000 puntos\)/);
    expect(text('info')).toContain('Sin escala');
    expect(root.querySelector('[data-role="info"]').dataset.metric).toBe('unscaled');
    expect(text('notes')).toContain('no están validadas');
    expect(text('notes')).toContain('unidades arbitrarias');
  });

  it('si la URL prefirmada caduca durante la descarga, renueva y el modelo se carga igualmente', async () => {
    const backend = fakeBackend({
      storage: (url, generation) => (generation === 1 ? new Response('expired', { status: 403 }) : new Response(fixture(url.includes('model.glb') ? 'room-mesh.glb' : 'result-validated.json'))),
    });
    const { app, state } = mount(backend);
    await app.load(SCAN_ID);
    expect(state()).toBe('loaded');
    expect(backend.calls.models).toBe(2); // segunda consulta = URL renovada
    expect(app.session.requestCount).toBe(2);
  });

  it.each([
    [{ modelsStatus: 404, modelsBody: { error_code: 'MODEL_NOT_READY', message: 'x' } }, /todavía no tiene un modelo procesado/],
    [{ modelsStatus: 404, modelsBody: { error_code: 'SCAN_NOT_FOUND', message: 'x' } }, /No existe ese escaneo/],
    [{ modelsStatus: 503, modelsBody: { error_code: 'STORAGE_NOT_CONFIGURED', message: 'x' } }, /no tiene el almacenamiento configurado/],
    [{ storage: () => new Response('boom', { status: 500 }) }, /La descarga de model\.glb falló \(HTTP 500\)/],
    [{ storage: () => new Response(new Uint8Array([0, 1, 2, 3])) }, /mide 4 bytes|no es un GLB/],
    [{ storage: () => new Response('no', { status: 403 }) }, /rechazó la descarga/],
  ])('muestra un error explícito en el estado de error (%#)', async (options, message) => {
    const { app, state, text, root } = mount(fakeBackend(options));
    await app.load(SCAN_ID);
    expect(state()).toBe('error');
    expect(text('status')).toMatch(message);
    expect(root.querySelector('[data-role="status"]').getAttribute('role')).toBe('alert');
    expect(app.viewer.model).toBeNull();
    expect(text('status')).not.toMatch(/signed\.example|X-Amz/);
  });

  it('un GLB con la huella correcta pero inválido da INVALID_GLB, no un fallo silencioso', async () => {
    const junk = new TextEncoder().encode('esto no es un glb');
    const backend = fakeBackend({
      storage: () => new Response(junk),
      modelsBody: undefined,
    });
    // Se ajusta el contrato para que tamaño y huella coincidan con el contenido inválido.
    const original = backend.fetch;
    const digest = await crypto.subtle.digest('SHA-256', junk);
    const sha = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
    const patched = async (input, init) => {
      const response = await original(input, init);
      if (!String(input).endsWith('/models')) return response;
      const body = await response.json();
      body.artifacts[0].size_bytes = junk.length;
      body.artifacts[0].sha256 = sha;
      return new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } });
    };
    const { app, state, text } = mount({ fetch: patched, calls: backend.calls });
    await app.load(SCAN_ID);
    expect(state()).toBe('error');
    expect(text('status')).toMatch(/no es un GLB válido/);
  });

  it('result.json es informativo: si falla, el modelo sigue visible', async () => {
    const backend = fakeBackend({
      storage: (url) => (url.includes('result.json') ? new Response('{}', { status: 500 }) : new Response(fixture('room-mesh.glb'))),
    });
    const { app, state, text } = mount(backend);
    await app.load(SCAN_ID);
    expect(state()).toBe('loaded');
    expect(app.viewer.model).not.toBeNull();
    expect(text('notes')).toMatch(/No se pudieron cargar los metadatos/);
  });

  it('valida el identificador antes de consultar nada', async () => {
    const backend = fakeBackend();
    const { app, state, text } = mount(backend);
    await app.load('../secreto');
    expect(state()).toBe('error');
    expect(text('status')).toMatch(/identificador del escaneo no es válido/);
    expect(backend.calls.models).toBe(0);
  });

  it('sin URL del backend configurada lo dice, sin inventar ninguna', async () => {
    const backend = fakeBackend();
    const root = document.createElement('div');
    document.body.append(root);
    const app = new ViewerApp({
      root, config: { apiBaseUrl: null, scanId: null }, fetchImpl: backend.fetch,
      createViewer: (stage) => new ModelViewer(stage, { createRenderer: fakeRenderer }),
    });
    apps.push(app);
    await app.load(SCAN_ID);
    expect(root.querySelector('[data-role="status"]').textContent).toMatch(/VITE_SCANIT_API_BASE_URL/);
    expect(backend.calls.models).toBe(0);
  });

  it('el botón Recargar vuelve a pedir URLs frescas y una carga nueva reemplaza a la anterior', async () => {
    const backend = fakeBackend();
    const { app, root, state } = mount(backend);
    await app.load(SCAN_ID);
    root.querySelector('[data-role="reload"]').click();
    await vi.waitFor(() => expect(backend.calls.models).toBe(2));
    await vi.waitFor(() => expect(state()).toBe('loaded'));
    expect(backend.calls.storage.some((c) => c.url.includes('gen2'))).toBe(true);
  });

  it('el formulario carga el escaneo escrito', async () => {
    const backend = fakeBackend();
    const { root, state } = mount(backend);
    root.querySelector('[data-role="scan-input"]').value = SCAN_ID;
    root.querySelector('[data-role="scan-form"]').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    await vi.waitFor(() => expect(state()).toBe('loaded'));
  });

  it('el texto del backend nunca se interpreta como HTML', async () => {
    const hostile = JSON.parse(fixture('result-validated.json').toString());
    hostile.warnings = [{ code: 'X', message: '<img src=x onerror=alert(1)>' }];
    hostile.metric_status = 'approximate';
    const backend = fakeBackend({
      storage: (url) => new Response(url.includes('result.json') ? JSON.stringify(hostile) : fixture('room-mesh.glb')),
      modelsBody: undefined,
    });
    const original = backend.fetch;
    const hostileBytes = new TextEncoder().encode(JSON.stringify(hostile));
    const digest = await crypto.subtle.digest('SHA-256', hostileBytes);
    const sha = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
    const patched = async (input, init) => {
      const response = await original(input, init);
      if (!String(input).endsWith('/models')) return response;
      const body = await response.json();
      body.artifacts[1].size_bytes = hostileBytes.length;
      body.artifacts[1].sha256 = sha;
      return new Response(JSON.stringify(body), { status: 200 });
    };
    const { app, root } = mount({ fetch: patched, calls: backend.calls });
    await app.load(SCAN_ID);
    expect(root.querySelector('[data-role="notes"] img')).toBeNull();
    expect(root.querySelector('[data-role="notes"]').textContent).toContain('<img src=x');
    expect(fixtureBytes('room-mesh.glb').length).toBeGreaterThan(0);
  });
});

describe('metadatos de result.json', () => {
  it('describeResult rechaza algo que no es result.json', () => {
    expect(() => describeResult({})).toThrow();
    expect(() => describeResult(null)).toThrow();
  });

  it('describe un resultado aproximado como no validado', () => {
    const { rows, notes, metricStatus } = describeResult({ metric_status: 'approximate', scale_source: 'aruco_scan', calibration_status: 'REFERENCE_DETECTED', provenance: { reconstruction: 'colmap_sfm+mvs' }, spatial_result: { coordinate_system: { unit: 'm' } } });
    expect(metricStatus).toBe('approximate');
    expect(Object.fromEntries(rows)).toMatchObject({ 'Estado métrico': 'Escala aproximada', Unidad: 'metros' });
    expect(notes.join(' ')).toContain('no están validadas');
  });
});
