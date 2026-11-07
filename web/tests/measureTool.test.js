import * as THREE from 'three';
import { afterEach, describe, expect, it } from 'vitest';
import { parseGlb } from '../src/glb.js';
import { PointMeasureTool } from '../src/measureTool.js';
import { MeasurementOverlay } from '../src/overlay.js';
import { normalizeMeasurements } from '../src/measurements.js';
import { ModelViewer } from '../src/viewer.js';
import { fakeRenderer, fixture, fixtureBytes } from './helpers.js';

const WIDTH = 800;
const HEIGHT = 600;
const result = (name) => JSON.parse(fixture(name).toString());

afterEach(() => document.body.replaceChildren());

async function setup({ scale = { unit: 'm', metricStatus: 'validated' }, snap = true } = {}) {
  const container = document.createElement('div');
  Object.defineProperty(container, 'clientWidth', { value: WIDTH, configurable: true });
  Object.defineProperty(container, 'clientHeight', { value: HEIGHT, configurable: true });
  document.body.append(container);
  const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
  viewer.setModel((await parseGlb(fixtureBytes('room-mesh.glb'))).scene);
  viewer.camera.updateMatrixWorld();
  const element = viewer.renderer.domElement;
  element.getBoundingClientRect = () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT, right: WIDTH, bottom: HEIGHT });
  const states = [];
  const snapPoints = snap ? result('result-validated.json').spatial_result.measurement_points : [];
  const tool = new PointMeasureTool({
    getModel: () => viewer.model, camera: viewer.camera, element, snapPoints, scale, onChange: (state) => states.push(state),
  });
  const screen = (x, y, z) => {
    const p = new THREE.Vector3(x, y, z).project(viewer.camera);
    return [((p.x + 1) / 2) * WIDTH, ((1 - p.y) / 2) * HEIGHT];
  };
  return { viewer, tool, states, screen, element, container };
}

describe('herramienta de medición por puntos', () => {
  it('dos toques sobre esquinas dan la distancia entre ellas, imantada a las esquinas detectadas', async () => {
    const { tool, states, screen } = await setup();
    expect(tool.tap(...screen(0, 0, 0))).toBe(true);
    expect(states.at(-1).points[0]).toEqual({ position: [0, 0, 0], snapId: 'corner-1-floor' });
    expect(states.at(-1).distance).toBeNull();
    tool.tap(...screen(4, 0, 0));
    const state = states.at(-1);
    expect(state.points.map((p) => p.snapId)).toEqual(['corner-1-floor', 'corner-2-floor']);
    expect(state.distance).toBeCloseTo(4);
    expect(state.text).toBe('4.000 m');
    expect(state.metricStatus).toBe('validated');
  });

  it('un tercer toque empieza una medición nueva', async () => {
    const { tool, states, screen } = await setup();
    tool.tap(...screen(0, 0, 0));
    tool.tap(...screen(4, 0, 0));
    tool.tap(...screen(4, 0, 5));
    expect(states.at(-1).points).toHaveLength(1);
    expect(states.at(-1).distance).toBeNull();
  });

  it('sin esquina cerca, mide sobre la superficie del modelo (rayo)', async () => {
    const { tool, screen } = await setup({ snap: false });
    const hit = tool.pick(...screen(2, 2.5, 2.5));          // centro del techo
    expect(hit.snapId).toBeNull();
    expect(hit.position.y).toBeCloseTo(2.5, 3);
  });

  it('no mide sobre una capa oculta: el rayo la atraviesa', async () => {
    const container = document.createElement('div');
    Object.defineProperty(container, 'clientWidth', { value: WIDTH, configurable: true });
    Object.defineProperty(container, 'clientHeight', { value: HEIGHT, configurable: true });
    document.body.append(container);
    const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewer.setModel((await parseGlb(fixtureBytes('room-layers.glb'))).scene);   // estructura visible, detalle oculto
    viewer.camera.updateMatrixWorld();
    const element = viewer.renderer.domElement;
    element.getBoundingClientRect = () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT, right: WIDTH, bottom: HEIGHT });
    const tool = new PointMeasureTool({
      getModel: () => viewer.model, camera: viewer.camera, element, snapPoints: [], scale: { unit: 'm', metricStatus: 'validated' },
    });
    const p = new THREE.Vector3(2, 2.5, 2.5).project(viewer.camera);                    // centro del techo
    const at = [((p.x + 1) / 2) * WIDTH, ((1 - p.y) / 2) * HEIGHT];
    // Las dos capas tienen un techo en y = 2,5: con la estructura visible hay un impacto...
    expect(tool.pick(...at)).not.toBeNull();
    // ...y si se oculta todo el modelo, el rayo no debe fijar ningún punto.
    viewer.layers.structure.visible = false;
    expect(tool.pick(...at)).toBeNull();
  });

  it('un toque fuera del modelo no fija ningún punto', async () => {
    const { tool, states } = await setup({ snap: false });
    expect(tool.tap(2, 2)).toBe(false);                       // esquina de la pantalla: fondo
    expect(states).toHaveLength(0);
  });

  it('con escala aproximada marca "aprox."; sin escala usa u.a. y nunca metros', async () => {
    const approx = await setup({ scale: { unit: 'm', metricStatus: 'approximate' } });
    approx.tool.tap(...approx.screen(0, 0, 0));
    approx.tool.tap(...approx.screen(4, 0, 0));
    expect(approx.states.at(-1).text).toBe('4.000 m (aprox.)');

    const unscaled = await setup({ scale: { unit: 'arbitrary_unit', metricStatus: 'unscaled' } });
    unscaled.tool.tap(...unscaled.screen(0, 0, 0));
    unscaled.tool.tap(...unscaled.screen(4, 0, 0));
    expect(unscaled.states.at(-1).text).toBe('4.000 u.a. (sin escala)');
    expect(unscaled.states.at(-1).text).not.toMatch(/\bm\b/);
  });

  it('solo un toque corto y quieto cuenta; un arrastre (órbita) no mide', async () => {
    const { tool, element, states, screen } = await setup();
    tool.enable();
    const [x, y] = screen(0, 0, 0);
    const fire = (type, { timeStamp, ...props }) => {
      const event = Object.assign(new Event(type), { pointerId: 1, ...props });
      Object.defineProperty(event, 'timeStamp', { value: timeStamp });
      element.dispatchEvent(event);
    };
    fire('pointerdown', { clientX: x, clientY: y, timeStamp: 100 });
    fire('pointerup', { clientX: x + 60, clientY: y, timeStamp: 200 });             // arrastre
    expect(states).toHaveLength(0);
    fire('pointerdown', { clientX: x, clientY: y, timeStamp: 1000 });
    fire('pointerup', { clientX: x, clientY: y, timeStamp: 2000 });                 // largo
    expect(states).toHaveLength(0);
    fire('pointerdown', { clientX: x, clientY: y, timeStamp: 3000 });
    fire('pointerup', { clientX: x + 2, clientY: y, timeStamp: 3100 });             // toque
    expect(states).toHaveLength(1);
    tool.disable();
    fire('pointerdown', { clientX: x, clientY: y, timeStamp: 4000 });
    fire('pointerup', { clientX: x, clientY: y, timeStamp: 4050 });
    expect(states).toHaveLength(1);                                                  // desactivada
  });

  it('reset borra la medición', async () => {
    const { tool, states, screen } = await setup();
    tool.tap(...screen(0, 0, 0));
    tool.reset();
    expect(states.at(-1).points).toEqual([]);
  });

  it('mide también sobre una nube de puntos', async () => {
    const container = document.createElement('div');
    Object.defineProperty(container, 'clientWidth', { value: WIDTH });
    Object.defineProperty(container, 'clientHeight', { value: HEIGHT });
    document.body.append(container);
    const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewer.setModel((await parseGlb(fixtureBytes('room-points.glb'))).scene);
    viewer.camera.updateMatrixWorld();
    const element = viewer.renderer.domElement;
    element.getBoundingClientRect = () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT });
    const tool = new PointMeasureTool({ getModel: () => viewer.model, camera: viewer.camera, element, scale: { unit: 'arbitrary_unit', metricStatus: 'unscaled' }, onChange: () => {} });
    let found = null;
    for (let y = 150; y < 450 && !found; y += 10) for (let x = 200; x < 600 && !found; x += 10) found = tool.pick(x, y);
    expect(found).not.toBeNull();
  });
});

describe('superposición de mediciones sobre el modelo', () => {
  async function overlay() {
    const container = document.createElement('div');
    document.body.append(container);
    const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewer.setModel((await parseGlb(fixtureBytes('room-mesh.glb'))).scene);
    viewer.camera.updateMatrixWorld();
    const layer = document.createElement('div');
    document.body.append(layer);
    return { viewer, overlay: new MeasurementOverlay({ scene: viewer.scene, camera: viewer.camera, container: layer, radius: () => viewer.radius() }), layer };
  }

  it('dibuja línea, dos puntos y una etiqueta con valor, error y estado de cada medición', async () => {
    const { viewer, overlay: o, layer } = await overlay();
    const list = normalizeMeasurements(result('result-validated.json'));
    const withPoints = list.filter((m) => o.addMeasurement(m));
    expect(withPoints).toHaveLength(6);                                  // la altura no tiene extremos
    expect(layer.querySelectorAll('.label')).toHaveLength(6);
    const wall = layer.querySelector('[data-measurement="wall-1-length"]');
    expect(wall.textContent).toBe('Longitud de wall-1: 4.000 m');
    expect(wall.dataset.status).toBe('validated');
    expect(wall.classList.contains('label-validated')).toBe(true);
    const group = viewer.scene.getObjectByName('wall-1-length');
    expect(group.children.filter((c) => c.isLine)).toHaveLength(1);
    expect(group.children.filter((c) => c.isMesh)).toHaveLength(2);
  });

  it('las etiquetas siguen a la cámara y se ocultan si quedan detrás o fuera de la pantalla', async () => {
    const { viewer, overlay: o, layer } = await overlay();
    o.add({ id: 'a', start: [0, 0, 0], end: [4, 0, 0], text: 'A', status: 'validated' });
    o.update(800, 600);
    const label = layer.querySelector('[data-measurement="a"]');
    expect(label.style.display).toBe('');
    expect(label.style.transform).toMatch(/translate\(-50%, -100%\) translate\([\d.]+px, [\d.]+px\)/);
    viewer.camera.position.set(2, 0, 50);                                // mira hacia el modelo desde lejos: sigue visible
    viewer.camera.lookAt(2, 0, 0);
    viewer.camera.updateMatrixWorld();
    o.update(800, 600);
    expect(label.style.display).toBe('');
    viewer.camera.lookAt(2, 0, 100);                                     // mira hacia el lado contrario: queda detrás
    viewer.camera.updateMatrixWorld();
    o.update(800, 600);
    expect(label.style.display).toBe('none');
  });

  it('seleccionar resalta una medición y atenúa las demás; ocultar quita líneas y etiquetas', async () => {
    const { overlay: o, layer } = await overlay();
    o.add({ id: 'a', start: [0, 0, 0], end: [4, 0, 0], text: 'A', status: 'validated' });
    o.add({ id: 'b', start: [0, 0, 0], end: [0, 0, 5], text: 'B', status: 'unscaled' });
    o.select('a');
    expect(layer.querySelector('[data-measurement="a"]').classList.contains('selected')).toBe(true);
    expect(o.items.get('b').object.children[0].material.opacity).toBeLessThan(1);
    expect(o.items.get('a').object.children[0].material.opacity).toBe(1);
    expect(o.midpoint('a').toArray()).toEqual([2, 0, 0]);
    o.setVisible(false);
    expect(layer.querySelector('[data-measurement="a"]').hidden).toBe(true);
    expect(o.group.children.every((c) => c.visible === false)).toBe(true);
  });

  it('el texto se escribe con textContent: el HTML del backend no se interpreta', async () => {
    const { overlay: o, layer } = await overlay();
    o.add({ id: 'x', start: [0, 0, 0], end: [1, 0, 0], text: '<img src=x onerror=alert(1)>', status: 'unscaled' });
    expect(layer.querySelector('img')).toBeNull();
    expect(layer.textContent).toContain('<img src=x');
  });

  it('eliminar y limpiar liberan geometría y etiquetas', async () => {
    const { overlay: o, layer } = await overlay();
    o.add({ id: 'a', start: [0, 0, 0], end: [1, 0, 0], text: 'A', status: 'validated' });
    o.remove('a');
    expect(layer.querySelectorAll('.label')).toHaveLength(0);
    expect(o.group.children).toHaveLength(0);
    o.add({ id: 'b', start: [0, 0, 0], end: [1, 0, 0], text: 'B', status: 'validated' });
    o.clear();
    expect(o.items.size).toBe(0);
  });
});
