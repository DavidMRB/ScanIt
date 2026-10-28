import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { parseGlb } from '../src/glb.js';
import { ModelViewer } from '../src/viewer.js';
import { fakeRenderer, fixtureBytes } from './helpers.js';

function makeViewer() {
  const container = document.createElement('div');
  document.body.append(container);
  const renderer = fakeRenderer();
  return { container, renderer, viewer: new ModelViewer(container, { createRenderer: () => renderer }) };
}

describe('GLB del backend', () => {
  it('interpreta la malla exportada por el backend con su geometría y sus colores', async () => {
    const { scene, asset } = await parseGlb(fixtureBytes('room-mesh.glb'));
    const meshes = [];
    scene.traverse((o) => o.isMesh && meshes.push(o));
    expect(meshes).toHaveLength(1);
    expect(meshes[0].geometry.attributes.position.count).toBe(8);
    expect(meshes[0].geometry.index.count / 3).toBe(12);
    expect(meshes[0].geometry.attributes.color).toBeDefined();
    const box = new THREE.Box3().setFromObject(scene);
    expect(box.min.toArray()).toEqual([0, 0, 0]);
    expect(box.max.toArray()).toEqual([4, 2.5, 5]); // y arriba, metros, sin conversión de ejes
    expect(asset.extras).toMatchObject({ unit: 'm', scale_source: 'aruco_scan' });
  });

  it('interpreta una nube de puntos (primitiva POINTS del contrato)', async () => {
    const { scene } = await parseGlb(fixtureBytes('room-points.glb'));
    const clouds = [];
    scene.traverse((o) => o.isPoints && clouds.push(o));
    expect(clouds).toHaveLength(1);
    expect(clouds[0].geometry.attributes.position.count).toBe(2000);
  });

  it('un archivo que no es GLB es un error explícito', async () => {
    await expect(parseGlb(new Uint8Array([1, 2, 3, 4]))).rejects.toMatchObject({ code: 'INVALID_GLB' });
    const truncated = fixtureBytes('room-mesh.glb').slice(0, 40);
    await expect(parseGlb(truncated)).rejects.toMatchObject({ code: 'INVALID_GLB' });
  });
});

describe('ModelViewer', () => {
  it('se inicializa con escena, cámara, luces, controles y bucle de render', () => {
    const { viewer, renderer, container } = makeViewer();
    expect(container.contains(renderer.domElement)).toBe(true);
    expect(viewer.scene.background).toBeInstanceOf(THREE.Color);
    expect(viewer.scene.children.some((c) => c.isHemisphereLight)).toBe(true);
    expect(viewer.scene.children.some((c) => c.isDirectionalLight)).toBe(true);
    expect(renderer.setAnimationLoop).toHaveBeenCalledWith(expect.any(Function));
    expect(viewer.controls.enableRotate && viewer.controls.enableZoom && viewer.controls.enablePan).toBe(true);
    const loop = renderer.setAnimationLoop.mock.calls[0][0];
    loop();
    expect(renderer.render).toHaveBeenCalledWith(viewer.scene, viewer.camera);
  });

  it('encuadra la malla: objetivo en su centro, cámara fuera y plano lejano suficiente', async () => {
    const { viewer } = makeViewer();
    const { scene } = await parseGlb(fixtureBytes('room-mesh.glb'));
    viewer.setModel(scene);
    expect(viewer.stats).toMatchObject({ primitive: 'mesh', vertices: 8, triangles: 12 });
    expect(viewer.controls.target.toArray()).toEqual([2, 1.25, 2.5]);
    const radius = Math.hypot(4, 2.5, 5) / 2;
    const distance = viewer.camera.position.distanceTo(viewer.controls.target);
    expect(distance).toBeGreaterThan(radius);
    expect(viewer.camera.far).toBeGreaterThan(distance + radius);
    expect(viewer.camera.near).toBeLessThan(distance - radius);
    // Todo el modelo cabe en el encuadre.
    viewer.camera.updateMatrixWorld();
    const frustum = new THREE.Frustum().setFromProjectionMatrix(
      new THREE.Matrix4().multiplyMatrices(viewer.camera.projectionMatrix, viewer.camera.matrixWorldInverse),
    );
    expect(frustum.intersectsBox(new THREE.Box3().setFromObject(scene))).toBe(true);
    for (const corner of [[0, 0, 0], [4, 0, 0], [0, 2.5, 5], [4, 2.5, 5]]) {
      expect(frustum.containsPoint(new THREE.Vector3(...corner))).toBe(true);
    }
  });

  it('la nube de puntos se encuadra y se dimensiona según el modelo', async () => {
    const { viewer } = makeViewer();
    const { scene } = await parseGlb(fixtureBytes('room-points.glb'));
    viewer.setModel(scene);
    expect(viewer.stats).toMatchObject({ primitive: 'points', points: 2000 });
    const cloud = [];
    scene.traverse((o) => o.isPoints && cloud.push(o));
    expect(cloud[0].material.size).toBeGreaterThan(0.001);
    expect(cloud[0].material.size).toBeLessThan(0.5);
    expect(cloud[0].material.sizeAttenuation).toBe(true);
  });

  it('reencuadrar restaura la vista tras mover la cámara; rotar, zoom y pan están permitidos', async () => {
    const { viewer } = makeViewer();
    const { scene } = await parseGlb(fixtureBytes('room-mesh.glb'));
    viewer.setModel(scene);
    const home = viewer.camera.position.clone();
    viewer.camera.position.set(50, 50, 50);
    viewer.controls.target.set(9, 9, 9);
    viewer.frame();
    expect(viewer.camera.position.distanceTo(home)).toBeLessThan(1e-6);
    expect(viewer.controls.target.toArray()).toEqual([2, 1.25, 2.5]);
    expect(viewer.controls.minDistance).toBeGreaterThan(0);
    expect(viewer.controls.maxDistance).toBeGreaterThan(viewer.camera.position.distanceTo(viewer.controls.target));
  });

  it('un modelo sin geometría es un error y no sustituye al anterior', async () => {
    const { viewer } = makeViewer();
    const { scene } = await parseGlb(fixtureBytes('room-mesh.glb'));
    viewer.setModel(scene);
    expect(() => viewer.setModel(new THREE.Group())).toThrowError(expect.objectContaining({ code: 'EMPTY_MODEL' }));
    expect(viewer.model).toBe(scene);
  });

  it('al cambiar de modelo libera el anterior y dispose limpia todo', async () => {
    const { viewer, renderer, container } = makeViewer();
    const first = (await parseGlb(fixtureBytes('room-mesh.glb'))).scene;
    const geometries = [];
    first.traverse((o) => o.geometry && geometries.push(vi.spyOn(o.geometry, 'dispose')));
    viewer.setModel(first);
    viewer.setModel((await parseGlb(fixtureBytes('room-points.glb'))).scene);
    geometries.forEach((spy) => expect(spy).toHaveBeenCalled());
    expect(viewer.scene.children).not.toContain(first);

    viewer.dispose();
    expect(renderer.dispose).toHaveBeenCalled();
    expect(renderer.setAnimationLoop).toHaveBeenLastCalledWith(null);
    expect(container.contains(renderer.domElement)).toBe(false);
  });

  it('resize ajusta el renderer y el aspecto de la cámara', () => {
    const { viewer, renderer, container } = makeViewer();
    Object.defineProperty(container, 'clientWidth', { value: 800, configurable: true });
    Object.defineProperty(container, 'clientHeight', { value: 400, configurable: true });
    viewer.resize();
    expect(renderer.setSize).toHaveBeenLastCalledWith(800, 400, false);
    expect(viewer.camera.aspect).toBe(2);
  });
});
