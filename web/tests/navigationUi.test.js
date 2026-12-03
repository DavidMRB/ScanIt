import * as THREE from 'three';
import { afterEach, describe, expect, it } from 'vitest';
import { ViewerApp } from '../src/app.js';
import { ModelViewer } from '../src/viewer.js';
import { API, SCAN_ID, fakeBackend, fakeRenderer, fixture } from './helpers.js';

const apps = [];
afterEach(() => {
  apps.splice(0).forEach((app) => app.dispose());
  document.body.replaceChildren();
});

async function open(options = {}) {
  const root = document.createElement('div');
  document.body.append(root);
  const backend = fakeBackend(options);
  const app = new ViewerApp({
    root,
    config: { apiBaseUrl: API, scanId: null, embedded: options.embedded === true },
    fetchImpl: backend.fetch,
    createViewer: (stage) => new ModelViewer(stage, { createRenderer: fakeRenderer }),
  });
  apps.push(app);
  await app.load(SCAN_ID);
  const q = (role) => root.querySelector(`[data-role="${role}"]`);
  return { app, root, q, backend, items: () => [...root.querySelectorAll('[data-role="measurement-list"] > li')] };
}

describe('modos de navegación', () => {
  it('aplica textura y color de forma independiente en Estructura y Ambos', async () => {
    const { app, q } = await open({ embedded: true, glb: 'room-layers.glb' });
    const mesh = app.viewer.layers.structure;
    const editor = q('finishes');
    expect(editor.hidden).toBe(false);
    expect([...q('finish-surface').options].map((item) => item.label)).toEqual(
      ['Piso', 'Techo', 'Pared 1', 'Pared 2', 'Pared 3', 'Pared 4'],
    );
    const change = (role, value) => {
      const field = q(role);
      field.value = value;
      field.dispatchEvent(new Event('change'));
    };
    change('finish-surface', 'wall-1');
    change('finish-texture', 'brick');
    change('finish-color', '#3A5416');
    const wall = app.viewer.surfaceFinishes.materials.get('wall-1');
    expect(wall.map.isDataTexture).toBe(true);
    expect(wall.color.getHexString()).toBe('3a5416');
    change('finish-surface', 'floor-1');
    change('finish-texture', 'wood');
    expect(app.viewer.surfaceFinishes.materials.get('wall-1')).toBe(wall);
    expect(mesh.geometry.groups).toHaveLength(6);
    expect(mesh.material[0]).toBe(app.viewer.surfaceFinishes.base);
    q('layer-detail').click();
    expect(editor.hidden).toBe(true);
    q('layer-both').click();
    expect(editor.hidden).toBe(false);
    q('finish-reset').click();
    expect(app.viewer.surfaceFinishes.materials.has('floor-1')).toBe(false);
    expect(app.viewer.surfaceFinishes.materials.has('wall-1')).toBe(true);
  });
  it('antes de cargar un modelo los modos están desactivados', () => {
    const root = document.createElement('div');
    document.body.append(root);
    const app = new ViewerApp({ root, config: { apiBaseUrl: API, scanId: null }, fetchImpl: fakeBackend().fetch, createViewer: (s) => new ModelViewer(s, { createRenderer: fakeRenderer }) });
    apps.push(app);
    for (const role of ['mode-inspect', 'mode-walk', 'mode-measure']) expect(root.querySelector(`[data-role="${role}"]`).disabled).toBe(true);
  });

  it('con el modelo cargado se activan y empieza en Inspección', async () => {
    const { q } = await open();
    for (const role of ['mode-inspect', 'mode-walk', 'mode-measure']) expect(q(role).disabled).toBe(false);
    expect(q('mode-inspect').getAttribute('aria-pressed')).toBe('true');
    expect(q('joystick').hidden).toBe(true);
    expect(q('measure-bar').hidden).toBe(true);
  });

  it('Recorrido pone al usuario dentro de la habitación y muestra el joystick', async () => {
    const { q, app, root } = await open();
    q('mode-walk').click();
    expect(app.viewer.mode).toBe('walk');
    expect(q('mode-walk').getAttribute('aria-pressed')).toBe('true');
    expect(q('mode-inspect').getAttribute('aria-pressed')).toBe('false');
    expect(q('joystick').hidden).toBe(false);
    expect(root.dataset.mode).toBe('walk');
    // Límites reales del resultado (spatial_result): suelo en y = 0, ojos a 1,6 m, centro de la habitación de 4 x 5.
    expect(app.viewer.camera.position.toArray()).toEqual([2, 1.6, 2.5]);
    q('mode-inspect').click();
    expect(app.viewer.mode).toBe('inspect');
    expect(q('joystick').hidden).toBe(true);
  });

  it('el joystick mueve la cámara y se detiene al soltar', async () => {
    const { q, app } = await open();
    q('mode-walk').click();
    const joystick = q('joystick');
    joystick.getBoundingClientRect = () => ({ left: 0, top: 0, width: 120, height: 120 });
    const fire = (type, x, y) => joystick.dispatchEvent(Object.assign(new Event(type, { cancelable: true }), { pointerId: 7, clientX: x, clientY: y }));
    fire('pointerdown', 60, 0);                // arriba del todo: avanzar
    expect(app.viewer.walk.forward).toBeCloseTo(1);
    app.viewer.renderFrame(0);
    app.viewer.renderFrame(500);
    expect(app.viewer.camera.position.z).toBeLessThan(2.5);
    fire('pointerup', 60, 0);
    expect([app.viewer.walk.forward, app.viewer.walk.strafe]).toEqual([0, 0]);
  });

  it('en el visor embebido cambia solo la altura y conserva el valor al volver a Recorrido', async () => {
    const { q, app } = await open({ embedded: true });
    q('mode-walk').click();
    const { walk, camera } = app.viewer;
    walk.setAxis(1, 0);
    walk.update(0.2);
    walk.setAxis(0, 0);
    walk.look(15, 20);
    const { x, z } = camera.position;
    const direction = camera.quaternion.clone();
    const input = q('eye-height');
    expect(input.value).toBe('160');
    input.value = '152,5';
    input.dispatchEvent(new KeyboardEvent('keydown', { code: 'ArrowLeft', bubbles: true }));
    expect(walk.keys.size).toBe(0);
    q('eye-height-apply').click();
    expect(camera.position.toArray()).toEqual([x, 1.525, z]);
    expect(camera.quaternion.equals(direction)).toBe(true);

    walk.setAxis(1, 0);
    walk.update(0.2);
    expect(camera.position.y).toBe(1.525);
    input.value = '300';
    q('eye-height-apply').click();
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(camera.position.y).toBe(1.525);

    q('mode-inspect').click();
    expect(q('eye-height-form').hidden).toBe(true);
    q('mode-walk').click();
    q('frame').click();
    expect(input.value).toBe('152,5');
    expect(camera.position.y).toBe(1.525);
  });

  it('mantiene el recorrido proporcional y desactiva los centímetros en un escaneo sin escala', async () => {
    const { q, app } = await open({ result: 'result-unscaled.json' });
    q('mode-walk').click();
    expect(q('eye-height').disabled).toBe(true);
    expect(q('eye-height-apply').disabled).toBe(true);
    expect(q('eye-height-status').textContent).toContain('escala métrica');
    expect(app.viewer.camera.position.y).toBeCloseTo(1.6);
  });

  it('Medir muestra la barra de medición; al salir se borra la medición en curso', async () => {
    const { q, app } = await open();
    q('mode-measure').click();
    expect(q('measure-bar').hidden).toBe(false);
    expect(app.viewer.mode).toBe('measure');
    expect(app.navigation.tool.enabled).toBe(true);
    app.navigation.tool.points.push({ position: { toArray: () => [0, 0, 0] }, snapId: null });
    q('mode-inspect').click();
    expect(q('measure-bar').hidden).toBe(true);
    expect(app.navigation.tool.enabled).toBe(false);
    expect(app.navigation.tool.points).toEqual([]);
  });

  it('un cambio de modo imposible se explica en pantalla', async () => {
    const { q, app } = await open();
    app.viewer.setMode = () => { throw Object.assign(new Error('x'), { name: 'ViewerError', code: 'NO_MODEL' }); };
    q('mode-walk').click();
    expect(q('mode-message').textContent).toMatch(/No se pudo cambiar de modo|x/);
    expect(app.navigation.mode).toBe('inspect');
  });

  it('recargar o cargar otro escaneo reinicia los modos y las mediciones', async () => {
    const { q, app } = await open();
    q('mode-walk').click();
    await app.load(SCAN_ID);
    expect(app.viewer.mode).toBe('inspect');
    expect(q('mode-inspect').getAttribute('aria-pressed')).toBe('true');
  });
});

describe('lista de mediciones con su estado de validación', () => {
  it('muestra las mediciones del resultado con valor, estado métrico y error', async () => {
    const { items, q } = await open();
    expect(items()).toHaveLength(7);
    expect(q('measurements').hidden).toBe(false);
    const wall = items()[0];
    expect(wall.dataset.status).toBe('validated');
    expect(wall.querySelector('.measurement-label').textContent).toBe('Longitud de wall-1');
    expect(wall.querySelector('.measurement-value').textContent).toBe('4.000 m');
    expect(wall.querySelector('.badge').textContent).toBe('Escala por referencia');
    expect(wall.querySelector('.measurement-error').textContent).toBe('M_real 4.050 m · error 0.050 m (1.23 %)');
    expect(items()[1].querySelector('.measurement-error')).toBeNull();       // sin M_real, sin línea de error
  });

  it('las mediciones aproximadas se conservan y se marcan como aproximadas, con su advertencia', async () => {
    const { items } = await open({ result: 'result-approximate.json' });
    const height = items().find((li) => li.dataset.measurement === 'room-height');
    expect(height.dataset.status).toBe('approximate');
    expect(height.querySelector('.measurement-value').textContent).toBe('2.500 m (aprox.)');
    expect(height.querySelector('.badge').textContent).toBe('Escala aproximada');
    expect(height.querySelector('.measurement-warning').textContent).toMatch(/Escala aproximada/);
  });

  it('sin escala los valores van en unidades arbitrarias y el error no se calcula', async () => {
    const { items } = await open({ glb: 'room-points.glb', result: 'result-unscaled.json' });
    const height = items().find((li) => li.dataset.measurement === 'room-height');
    expect(height.dataset.status).toBe('unscaled');
    expect(height.querySelector('.measurement-value').textContent).toBe('2.500 u.a. (sin escala)');
    expect(height.querySelector('.badge').textContent).toBe('Sin escala');
    expect(height.querySelector('.measurement-error').textContent).toContain('no se puede calcular sin escala métrica');
    expect(items().every((li) => !/\d m\b/.test(li.querySelector('.measurement-value').textContent))).toBe(true);
  });

  it('muestra la cota de altura sobre Estructura y permite enfocarla desde el panel', async () => {
    const { app, root, items } = await open({ glb: 'room-layers.glb', embedded: true });
    expect(app.viewer.layerView).toBe('structure');
    expect(root.querySelectorAll('.labels .label')).toHaveLength(7);
    const height = app.viewer.scene.getObjectByName('room-height');
    expect(height.children.filter((child) => child.isMesh).map((point) => point.position.toArray()))
      .toEqual([[0, 0, 5], [0, 2.5, 5]]);
    items().find((li) => li.dataset.measurement === 'room-height').querySelector('button.link').click();
    const label = root.querySelector('.labels [data-measurement="room-height"]');
    expect(label.textContent).toBe('Altura (suelo a techo): 2.500 m');
    expect(label.classList.contains('selected')).toBe(true);
  });

  it('"Mostrar en el modelo" oculta y vuelve a mostrar las mediciones', async () => {
    const { q, root } = await open();
    const toggle = q('measurements-visible');
    toggle.checked = false;
    toggle.dispatchEvent(new Event('change'));
    expect([...root.querySelectorAll('.labels .label')].every((l) => l.hidden)).toBe(true);
    toggle.checked = true;
    toggle.dispatchEvent(new Event('change'));
    expect([...root.querySelectorAll('.labels .label')].every((l) => !l.hidden)).toBe(true);
  });

  it('"Ver en el modelo" resalta la medición y centra la vista en ella', async () => {
    const { items, app, root } = await open();
    const before = app.viewer.controls.target.clone();
    items()[0].querySelector('button.link').click();
    expect(items()[0].classList.contains('selected')).toBe(true);
    expect(root.querySelector('.label.selected').dataset.measurement).toBe('wall-1-length');
    expect(app.viewer.controls.target.distanceTo(before)).toBeGreaterThan(0.1);
    expect(app.viewer.controls.target.toArray().map((v) => +v.toFixed(2))).toEqual([2, 0, 0]);   // punto medio de la pared
  });

  it('si result.json falla no hay lista, pero el modelo sigue visible y se puede medir, sin escala', async () => {
    const { q, app, items } = await open({
      storage: (url) => (url.includes('result.json') ? new Response('x', { status: 500 }) : new Response(fixture('room-mesh.glb'))),
    });
    expect(app.state).toBe('loaded');
    expect(q('measurements').hidden).toBe(true);
    expect(items()).toHaveLength(0);
    expect(q('mode-walk').disabled).toBe(false);
    expect(q('mode-measure').disabled).toBe(false);
    // Sin metadatos no se sabe la escala: la medición se trata como "sin escala".
    expect(app.navigation.tool.scale).toEqual({ unit: 'arbitrary_unit', metricStatus: 'unscaled' });
    q('mode-walk').click();
    expect(app.viewer.mode).toBe('walk');           // límites por defecto: la caja del modelo
  });
});

describe('la medición del usuario respeta el estado de validación', () => {
  const pixelOf = (app) => {
    const camera = app.viewer.camera;
    app.viewer.renderer.domElement.getBoundingClientRect = () => ({ left: 0, top: 0, width: 800, height: 600 });
    camera.aspect = 800 / 600;
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
    return (x, y, z) => {
      const p = new THREE.Vector3(x, y, z).project(camera);
      return [((p.x + 1) / 2) * 800, ((1 - p.y) / 2) * 600];
    };
  };

  it('una distancia entre esquinas con escala por referencia se presenta con su estado', async () => {
    const { q, app, root } = await open();
    q('mode-measure').click();
    const px = pixelOf(app);
    app.navigation.tool.tap(...px(0, 0, 0));
    app.navigation.tool.tap(...px(4, 0, 5));
    const result = q('measure-result');
    expect(result.textContent).toMatch(/Distancia: 6\.403 m · Escala por referencia · entre esquinas detectadas/);
    expect(result.dataset.status).toBe('validated');
    expect(root.querySelector('.label-user').textContent).toBe('6.403 m');
    q('measure-clear').click();
    expect(result.textContent).toBe('');
    expect(root.querySelector('.label-user')).toBeNull();
  });

  it('sin escala la distancia es "u.a. (sin escala)" y nunca metros', async () => {
    const { q, app } = await open({ glb: 'room-points.glb', result: 'result-unscaled.json' });
    q('mode-measure').click();
    const px = pixelOf(app);
    app.navigation.tool.tap(...px(0, 0, 0));
    app.navigation.tool.tap(...px(4, 0, 0));
    expect(q('measure-result').textContent).toMatch(/Distancia: 4\.000 u\.a\. \(sin escala\) · Sin escala/);
    expect(q('measure-result').textContent).not.toMatch(/\d m\b/);
    expect(q('measure-result').dataset.status).toBe('unscaled');
  });
});

describe('modo embebido', () => {
  it('conserva los modos y la lista de mediciones dentro de la hoja de información', async () => {
    const { q, root } = await open({ embedded: true });
    expect(root.classList.contains('embedded')).toBe(true);
    expect(q('sheet').contains(q('measurements'))).toBe(true);
    expect(q('mode-walk').disabled).toBe(false);
  });
});
