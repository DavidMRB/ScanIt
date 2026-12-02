import * as THREE from 'three';
import { afterEach, describe, expect, it } from 'vitest';
import { parseGlb } from '../src/glb.js';
import { WalkController, WalkLimits, clampTarget, eyeHeightFor, pointInPolygon } from '../src/navigation.js';
import { ModelViewer } from '../src/viewer.js';
import { fakeRenderer, fixture, fixtureBytes } from './helpers.js';

const square = [[0, 0, 0], [4, 0, 0], [4, 0, 5], [0, 0, 5]];
// Habitación en L: 4 x 2 abajo y un brazo de 2 x 3 hacia +z.
const lShape = [[0, 0, 0], [4, 0, 0], [4, 0, 2], [2, 0, 2], [2, 0, 5], [0, 0, 5]];
const boundsOf = (polygon) => ({
  min: [Math.min(...polygon.map((p) => p[0])), 0, Math.min(...polygon.map((p) => p[2]))],
  max: [Math.max(...polygon.map((p) => p[0])), 2.5, Math.max(...polygon.map((p) => p[2]))],
});

describe('límites del recorrido', () => {
  it('pointInPolygon distingue dentro y fuera, también en una habitación en L', () => {
    expect(pointInPolygon(2, 2.5, square)).toBe(true);
    expect(pointInPolygon(5, 2.5, square)).toBe(false);
    expect(pointInPolygon(1, 4, lShape)).toBe(true);     // brazo
    expect(pointInPolygon(3, 4, lShape)).toBe(false);    // hueco de la L
    expect(pointInPolygon(3, 1, lShape)).toBe(true);
  });

  it('mantiene un margen con las paredes (relativo al tamaño, válido con o sin escala)', () => {
    const limits = new WalkLimits(boundsOf(square), square);
    expect(limits.margin).toBeCloseTo(Math.hypot(4, 5) * 0.03);
    expect(limits.contains(2, 2.5)).toBe(true);
    expect(limits.contains(0.05, 2.5)).toBe(false);       // pegado a la pared
    expect(limits.contains(2, 5.5)).toBe(false);          // fuera
  });

  it('en una habitación en L no se puede atravesar el hueco ni salir al exterior', () => {
    const limits = new WalkLimits(boundsOf(lShape), lShape);
    expect(limits.contains(1, 4)).toBe(true);
    expect(limits.contains(3, 4)).toBe(false);            // dentro de la caja, pero fuera del suelo
    expect(limits.contains(3, 1)).toBe(true);
  });

  it('un movimiento hacia una pared se desliza por ella o se detiene', () => {
    const limits = new WalkLimits(boundsOf(square), square);
    expect(limits.resolve(2, 2, 2.5, 2.5)).toEqual([2.5, 2.5]);          // libre
    expect(limits.resolve(2, 2, 9, 2.5)).toEqual([2, 2.5]);              // contra la pared +x: avanza solo en z
    expect(limits.resolve(2, 2, 2.5, 9)).toEqual([2.5, 2]);
    expect(limits.resolve(2, 2, 9, 9)).toEqual([2, 2]);                  // esquina: se queda
  });

  it('sin suelo detectado usa el recinto del modelo', () => {
    const limits = new WalkLimits(boundsOf(square), null);
    expect(limits.floorPolygon).toBeNull();
    expect(limits.contains(2, 2)).toBe(true);
    expect(limits.contains(-1, 2)).toBe(false);
  });

  it('el punto de partida es transitable (centro del suelo, o del recinto si el centroide cae en el hueco)', () => {
    const l = new WalkLimits(boundsOf(lShape), lShape);
    const [x, z] = l.startPoint();
    expect(l.contains(x, z)).toBe(true);
    expect(new WalkLimits(boundsOf(square), square).startPoint()).toEqual([2, 2.5]);
  });
});

describe('altura de los ojos', () => {
  it('1,6 m con escala métrica; proporcional a la habitación sin ella; nunca sobre el techo', () => {
    expect(eyeHeightFor({ unit: 'm', roomHeight: 2.5 })).toBe(1.6);
    expect(eyeHeightFor({ unit: 'arbitrary_unit', roomHeight: 1 })).toBeCloseTo(0.64);
    expect(eyeHeightFor({ unit: 'm', roomHeight: 1.5 })).toBeCloseTo(1.35);   // techo bajo: 90 % de la altura
  });
});

describe('WalkController', () => {
  const make = () => {
    const camera = new THREE.PerspectiveCamera();
    const element = document.createElement('div');
    const walk = new WalkController(camera, element);
    const limits = new WalkLimits(boundsOf(square), square);
    walk.enter(limits, { eyeHeight: 1.6, roomExtent: Math.hypot(4, 5) });
    return { walk, camera, element, limits };
  };
  const key = (code, type = 'keydown') => window.dispatchEvent(new KeyboardEvent(type, { code }));
  afterEach(() => document.body.replaceChildren());

  it('entra en el centro del suelo, a la altura de los ojos, mirando hacia -z', () => {
    const { camera } = make();
    expect(camera.position.toArray()).toEqual([2, 1.6, 2.5]);
    const direction = camera.getWorldDirection(new THREE.Vector3());
    expect(direction.z).toBeCloseTo(-1);
  });

  it('W avanza hacia donde mira, S retrocede, A/D se desplazan; la altura no cambia', () => {
    const { walk, camera } = make();
    key('KeyW');
    walk.update(0.5);
    key('KeyW', 'keyup');
    expect(camera.position.z).toBeLessThan(2.5);
    expect(camera.position.x).toBeCloseTo(2);
    expect(camera.position.y).toBe(1.6);
    const z = camera.position.z;
    key('KeyS');
    walk.update(0.5);
    key('KeyS', 'keyup');
    expect(camera.position.z).toBeCloseTo(2.5, 5);
    expect(z).toBeLessThan(camera.position.z);
    key('KeyD');
    walk.update(0.5);
    key('KeyD', 'keyup');
    expect(camera.position.x).toBeGreaterThan(2);
    key('KeyA');
    walk.update(0.5);
    key('KeyA', 'keyup');
    expect(camera.position.x).toBeCloseTo(2, 5);
  });

  it('girar cambia hacia dónde se avanza; la inclinación vertical está limitada', () => {
    const { walk, camera } = make();
    walk.look(-Math.PI / 2 / 0.005, 0);   // 90° a la izquierda: mira hacia -x
    key('KeyW');
    walk.update(0.5);
    key('KeyW', 'keyup');
    expect(camera.position.x).toBeLessThan(2);
    expect(camera.position.z).toBeCloseTo(2.5);
    walk.look(0, -100000);
    expect(walk.pitch).toBeCloseTo(THREE.MathUtils.degToRad(80));
    walk.look(0, 100000);
    expect(walk.pitch).toBeCloseTo(-THREE.MathUtils.degToRad(80));
  });

  it('no atraviesa las paredes aunque se mantenga pulsado mucho tiempo', () => {
    const { walk, camera, limits } = make();
    key('KeyW');
    for (let i = 0; i < 400; i += 1) walk.update(0.1);
    key('KeyW', 'keyup');
    expect(limits.contains(camera.position.x, camera.position.z)).toBe(true);
    expect(camera.position.z).toBeGreaterThanOrEqual(limits.margin);
    expect(camera.position.z).toBeLessThan(limits.margin + 0.5);
  });

  it('la velocidad es relativa al tamaño de la habitación (6 s para atravesarla)', () => {
    const { walk } = make();
    expect(walk.speed).toBeCloseTo(Math.hypot(4, 5) / 6);
  });

  it('el eje virtual (joystick) mueve sin teclado y se normaliza en diagonal', () => {
    const { walk, camera } = make();
    walk.setAxis(1, 0);
    walk.update(0.5);
    const straight = 2.5 - camera.position.z;
    walk.setAxis(0, 0);
    camera.position.set(2, 1.6, 2.5);
    walk.setAxis(1, 1);
    walk.update(0.5);
    const diagonal = Math.hypot(camera.position.x - 2, camera.position.z - 2.5);
    expect(diagonal).toBeCloseTo(straight, 5);          // en diagonal no va más rápido
    walk.setAxis(9, -9);
    expect([walk.forward, walk.strafe]).toEqual([1, -1]);
  });

  it('arrastrar sobre la vista gira la cámara; al salir se sueltan teclas y manejadores', () => {
    const { walk, element, camera } = make();
    const down = new Event('pointerdown');
    Object.assign(down, { pointerId: 1, clientX: 100, clientY: 100, pointerType: 'touch' });
    element.dispatchEvent(down);
    const move = new Event('pointermove');
    Object.assign(move, { pointerId: 1, clientX: 140, clientY: 100 });
    element.dispatchEvent(move);
    expect(walk.yaw).toBeLessThan(0);
    walk.leave();
    const yaw = walk.yaw;
    element.dispatchEvent(Object.assign(new Event('pointermove'), { pointerId: 1, clientX: 300, clientY: 100 }));
    key('KeyW');
    walk.update(1);
    expect(walk.yaw).toBe(yaw);
    expect(camera.position.z).toBeCloseTo(2.5);
  });
});

describe('inspección con límites', () => {
  it('clampTarget devuelve cuánto hay que mover el objetivo para volver al recinto', () => {
    const box = new THREE.Box3(new THREE.Vector3(0, 0, 0), new THREE.Vector3(4, 2.5, 5));
    expect(clampTarget(new THREE.Vector3(2, 1, 2), box).toArray()).toEqual([0, 0, 0]);
    expect(clampTarget(new THREE.Vector3(10, 1, -3), box).toArray()).toEqual([-6, 0, 3]);
  });
});

describe('ModelViewer: modos y límites', () => {
  const viewers = [];
  afterEach(() => {
    viewers.splice(0).forEach((v) => v.dispose());
    document.body.replaceChildren();
  });
  async function loaded(file = 'room-mesh.glb') {
    const container = document.createElement('div');
    document.body.append(container);
    const viewer = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewers.push(viewer);
    viewer.setModel((await parseGlb(fixtureBytes(file))).scene);
    return viewer;
  }

  it('la órbita no puede alejar el objetivo mucho más allá del recinto (pan limitado)', async () => {
    const viewer = await loaded();
    viewer.controls.target.set(500, 0, 500);
    viewer.camera.position.add(new THREE.Vector3(500, 0, 500));
    viewer.renderFrame(0);
    const { inspectBox } = viewer.navigation;
    const tolerance = 1e-9;   // la sujeción deja el objetivo en el borde de la caja, salvo errores de coma flotante
    for (const axis of ['x', 'y', 'z']) {
      expect(viewer.controls.target[axis]).toBeLessThanOrEqual(inspectBox.max[axis] + tolerance);
      expect(viewer.controls.target[axis]).toBeGreaterThanOrEqual(inspectBox.min[axis] - tolerance);
    }
    expect(viewer.controls.target.x).toBeLessThan(10);
  });

  it('el modo recorrido coloca la cámara dentro de la habitación y al salir restaura la inspección', async () => {
    const viewer = await loaded();
    viewer.setNavigation({ bounds: { min: [0, 0, 0], max: [4, 3, 5] }, floorPolygon: square, unit: 'm' });
    const before = viewer.camera.position.clone();
    const target = viewer.controls.target.clone();
    viewer.setMode('walk');
    expect(viewer.mode).toBe('walk');
    expect(viewer.controls.enabled).toBe(false);
    expect(viewer.camera.position.toArray()).toEqual([2, 1.6, 2.5]);
    expect(viewer.camera.fov).toBe(70);
    viewer.renderFrame(0);
    viewer.setMode('inspect');
    expect(viewer.controls.enabled).toBe(true);
    expect(viewer.camera.fov).toBe(50);
    expect(viewer.camera.position.distanceTo(before)).toBeLessThan(1e-6);
    expect(viewer.controls.target.distanceTo(target)).toBeLessThan(1e-6);
  });

  it('sin escala la altura de los ojos es proporcional a la altura de la habitación', async () => {
    const viewer = await loaded();
    viewer.setNavigation({ bounds: { min: [0, 0, 0], max: [4, 3, 5] }, floorPolygon: square, unit: 'arbitrary_unit' });
    viewer.setMode('walk');
    expect(viewer.camera.position.y).toBeCloseTo(3 * 0.64);
  });

  it('mide la altura de ojos desde la superficie de suelo y limita por el techo reconstruido', async () => {
    const viewer = await loaded();
    viewer.setNavigation({
      bounds: { min: [0, -0.5, 0], max: [4, 4, 5] },
      floorPolygon: square.map(([x, , z]) => [x, 0.5, z]),
      ceilingY: 3,
      unit: 'm',
    });
    viewer.setMode('walk');
    viewer.setWalkEyeHeightMeters(1.55);
    expect(viewer.camera.position.y).toBeCloseTo(2.05);
    expect(() => viewer.setWalkEyeHeightMeters(2.5)).toThrow(/piso y el techo/);
    expect(viewer.walkEyeHeightMeters).toBe(1.55);
  });

  it('"Reencuadrar" en el recorrido vuelve al punto de partida', async () => {
    const viewer = await loaded();
    viewer.setNavigation({ bounds: { min: [0, 0, 0], max: [4, 2.5, 5] }, floorPolygon: square, unit: 'm' });
    viewer.setMode('walk');
    viewer.walk.setAxis(1, 0);
    viewer.walk.update(1);
    expect(viewer.camera.position.z).not.toBeCloseTo(2.5);
    viewer.frame();
    expect(viewer.camera.position.toArray()).toEqual([2, 1.6, 2.5]);
  });

  it('rechaza un modo desconocido y no recorre sin modelo', async () => {
    const container = document.createElement('div');
    document.body.append(container);
    const empty = new ModelViewer(container, { createRenderer: fakeRenderer });
    viewers.push(empty);
    expect(() => empty.setMode('volar')).toThrowError(expect.objectContaining({ code: 'INVALID_MODE' }));
    expect(() => empty.setMode('walk')).toThrowError(expect.objectContaining({ code: 'NO_MODEL' }));
    expect(empty.mode).toBe('inspect');
    expect(fixture('result-validated.json').length).toBeGreaterThan(0);
  });

  it('los callbacks por fotograma se ejecutan y se pueden retirar', async () => {
    const viewer = await loaded();
    let calls = 0;
    const off = viewer.onFrame(() => { calls += 1; });
    viewer.renderFrame(0);
    viewer.renderFrame(16);
    off();
    viewer.renderFrame(32);
    expect(calls).toBe(2);
  });
});
