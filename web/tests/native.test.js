import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import * as THREE from 'three';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ViewerApp } from '../src/app.js';
import { createNativeBridge } from '../src/bridge.js';
import { ModelViewer } from '../src/viewer.js';
import { API, SCAN_ID, fakeBackend, fakeRenderer } from './helpers.js';
import { parseGlb } from '../src/glb.js';
import { fixtureBytes } from './helpers.js';

const apps = [];
afterEach(() => {
  apps.splice(0).forEach((app) => app.dispose());
  document.body.replaceChildren();
});

function mount({ embedded = false, onState, backend = fakeBackend() } = {}) {
  const root = document.createElement('div');
  document.body.append(root);
  const app = new ViewerApp({
    root,
    config: { apiBaseUrl: API, scanId: null, embedded },
    fetchImpl: backend.fetch,
    onState,
    createViewer: (stage) => new ModelViewer(stage, { createRenderer: fakeRenderer }),
  });
  apps.push(app);
  return { app, root, backend };
}

describe('puente con la app iOS (WKWebView)', () => {
  it('envía los mensajes al handler nativo `scanitViewer`', () => {
    const postMessage = vi.fn();
    const bridge = createNativeBridge({ webkit: { messageHandlers: { scanitViewer: { postMessage } } } });
    expect(bridge.available).toBe(true);
    bridge.ready();
    bridge.state('loading', 'Consultando el backend…');
    expect(postMessage.mock.calls).toEqual([[{ type: 'ready' }], [{ type: 'state', state: 'loading', message: 'Consultando el backend…' }]]);
  });

  it('fuera de la app no hace nada y no falla', () => {
    const bridge = createNativeBridge({});
    expect(bridge.available).toBe(false);
    expect(() => { bridge.ready(); bridge.state('loaded', 'x'); }).not.toThrow();
  });

  it('un fallo del lado nativo no rompe el visor', () => {
    const bridge = createNativeBridge({ webkit: { messageHandlers: { scanitViewer: { postMessage() { throw new Error('nativo'); } } } } });
    expect(() => bridge.state('loaded', 'x')).not.toThrow();
  });

  it('notifica al nativo cada estado de la carga, sin URLs prefirmadas', async () => {
    const events = [];
    const { app } = mount({ onState: (state, message) => events.push([state, message]) });
    await app.load(SCAN_ID);
    const states = events.map(([state]) => state);
    expect(states[0]).toBe('idle');
    expect(states).toContain('loading');
    expect(states.at(-1)).toBe('loaded');
    expect(events.at(-1)[1]).toBe('Modelo cargado.');
    expect(JSON.stringify(events)).not.toMatch(/signed\.example|X-Amz|https?:\/\//);
  });

  it('notifica los errores al nativo', async () => {
    const events = [];
    const { app } = mount({ onState: (state, message) => events.push([state, message]), backend: fakeBackend({ modelsStatus: 404, modelsBody: { error_code: 'MODEL_NOT_READY', message: 'x' } }) });
    await app.load(SCAN_ID);
    expect(events.at(-1)).toEqual(['error', 'El escaneo todavía no tiene un modelo procesado.']);
  });
});

describe('modo embebido y panel plegable', () => {
  it('el modo embebido marca la raíz; el modo normal no', () => {
    expect(mount({ embedded: true }).root.classList.contains('embedded')).toBe(true);
    expect(mount({ embedded: false }).root.classList.contains('embedded')).toBe(false);
  });

  it('la hoja de información se despliega y se pliega con aria-expanded', () => {
    const { root } = mount({ embedded: true });
    const toggle = root.querySelector('[data-role="sheet-toggle"]');
    const sheet = root.querySelector('[data-role="sheet"]');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    toggle.click();
    expect(sheet.dataset.open).toBe('true');
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    toggle.click();
    expect(sheet.dataset.open).toBe('false');
  });
});

describe('controles táctiles', () => {
  async function loaded() {
    const container = document.createElement('div');
    document.body.append(container);
    const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewer.setModel((await parseGlb(fixtureBytes('room-mesh.glb'))).scene);
    return viewer;
  }

  it('un dedo gira y dos dedos hacen zoom y desplazan', async () => {
    const viewer = await loaded();
    expect(viewer.controls.touches).toEqual({ ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN });
    expect(viewer.renderer.domElement.style.touchAction).toBe('none'); // el navegador no interpreta el gesto
  });

  it('un doble toque reencuadra el modelo', async () => {
    const viewer = await loaded();
    const home = viewer.camera.position.clone();
    viewer.camera.position.set(40, 40, 40);
    const canvas = viewer.renderer.domElement;
    const tap = (timeStamp, x = 100, y = 100) => {
      const event = new Event('pointerup');
      Object.assign(event, { pointerType: 'touch', clientX: x, clientY: y });
      Object.defineProperty(event, 'timeStamp', { value: timeStamp });
      canvas.dispatchEvent(event);
    };
    tap(1000);
    expect(viewer.camera.position.distanceTo(home)).toBeGreaterThan(10);   // un toque solo no reencuadra
    tap(1150);
    expect(viewer.camera.position.distanceTo(home)).toBeLessThan(1e-6);
  });

  it('dos toques lentos o lejanos no cuentan como doble toque; el ratón tampoco', async () => {
    const viewer = await loaded();
    viewer.camera.position.set(40, 40, 40);
    const canvas = viewer.renderer.domElement;
    const send = (timeStamp, x, y, pointerType = 'touch') => {
      const event = new Event('pointerup');
      Object.assign(event, { pointerType, clientX: x, clientY: y });
      Object.defineProperty(event, 'timeStamp', { value: timeStamp });
      canvas.dispatchEvent(event);
    };
    send(1000, 100, 100); send(1600, 100, 100);       // lento
    send(2000, 100, 100); send(2100, 300, 300);       // lejos
    send(3000, 100, 100, 'mouse'); send(3100, 100, 100, 'mouse');
    expect(viewer.camera.position.distanceTo(new THREE.Vector3(40, 40, 40))).toBeLessThan(1e-9);
  });
});

describe('política de contenido de la app (web/native/csp.txt)', () => {
  const template = readFileSync(join(process.cwd(), 'native', 'csp.txt'), 'utf8').trim();
  const directives = Object.fromEntries(template.split(';').map((d) => d.trim().split(/\s+/)).map(([name, ...values]) => [name, values]));

  it('usa los marcadores que sustituye el código nativo', () => {
    expect(template).toContain('{{SELF}}');
    expect(template).toContain('{{API_ORIGIN}}');
  });

  it('es restrictiva: nada por defecto, sin scripts ni estilos inline y sin comodines amplios', () => {
    expect(directives['default-src']).toEqual(["'none'"]);
    expect(template).not.toMatch(/unsafe-inline|unsafe-eval/);
    expect(directives['script-src']).toEqual(['{{SELF}}']);
    expect(directives['frame-ancestors']).toEqual(["'none'"]);
    expect(directives['object-src']).toEqual(["'none'"]);
    expect(directives['base-uri']).toEqual(["'none'"]);
    expect(directives['form-action']).toEqual(["'none'"]);
  });

  it('solo permite conectar con el backend y con el almacenamiento R2 por https', () => {
    expect(directives['connect-src']).toEqual(['{{API_ORIGIN}}', 'https://*.r2.cloudflarestorage.com']);
    expect(template).not.toMatch(/(^|\s)(\*|https:|http:)(\s|;|$)/);
  });
});
