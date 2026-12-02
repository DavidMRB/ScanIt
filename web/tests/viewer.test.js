import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { parseGlb } from '../src/glb.js';
import { ModelViewer } from '../src/viewer.js';
import { fakeRenderer, fixture, fixtureBytes } from './helpers.js';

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

describe('capas del modelo (modo estructura / detalle)', () => {
  async function layered() {
    const { viewer } = makeViewer();
    const { scene, asset } = await parseGlb(fixtureBytes('room-layers.glb'));
    viewer.setModel(scene);
    return { viewer, scene, asset };
  }

  it('pone una pared horizontal en planta y alinea las UV sin mover la estructura', async () => {
    const { viewer } = await layered();
    const spatial = JSON.parse(fixture('result-validated.json')).spatial_result;
    const transform = new THREE.Matrix4().makeRotationY(0.23);
    for (const surface of spatial.surfaces) {
      surface.vertices = surface.vertices.map((vertex) => new THREE.Vector3(...vertex).applyMatrix4(transform).toArray());
    }
    spatial.coordinate_system.plan_reference_wall_id = 'wall-1';
    const structure = viewer.layers.structure;
    structure.geometry.applyMatrix4(transform);
    const position = structure.geometry.getAttribute('position');
    const verticesBefore = position.array.slice();
    expect(viewer.setPlanGeometry(spatial)).toBe(true);
    expect(viewer.configureSurfaceFinishes(spatial)).not.toBeNull();
    viewer.plan();
    viewer.camera.updateMatrixWorld();
    const [start, end] = spatial.surfaces.find((surface) => surface.id === 'wall-1').vertices;
    const project = (point) => new THREE.Vector3(...point).project(viewer.camera);
    expect(project(start).y).toBeCloseTo(project(end).y, 6);
    const uv = structure.geometry.getAttribute('uv1');
    const round = (value) => Math.round(value * 1e5);
    expect(new Set([0, 1, 2, 3].map((index) => round(uv.getX(index)))).size).toBe(2);
    expect(new Set([0, 1, 2, 3].map((index) => round(uv.getY(index)))).size).toBe(2);
    expect(position.array).toEqual(verticesBefore);
    viewer.dispose();
  });

  it('el GLB del backend trae un nodo por capa y la estructura va primero', async () => {
    const { scene, asset } = await layered();
    expect(scene.children.map((c) => c.name)).toEqual(['structure', 'detail']);
    expect(asset.extras).toMatchObject({ model_mode: 'both', layers: ['structure', 'detail'], default_layer: 'structure' });
  });

  it('la vista inicial es solo la estructura: la capa de detalle está oculta y no cuenta en las estadísticas', async () => {
    const { viewer, scene } = await layered();
    expect(viewer.hasLayers()).toBe(true);
    expect(viewer.layerView).toBe('structure');
    expect(scene.getObjectByName('structure').visible).toBe(true);
    expect(scene.getObjectByName('detail').visible).toBe(false);
    expect(viewer.stats).toMatchObject({ primitive: 'mesh', triangles: 12 });   // 4 paredes + suelo + techo
  });

  it('estructura, detalle y ambos alternan la visibilidad y las estadísticas', async () => {
    const { viewer, scene } = await layered();
    const structure = scene.getObjectByName('structure');
    const detail = scene.getObjectByName('detail');
    viewer.setLayerView('detail');
    expect([structure.visible, detail.visible]).toEqual([false, true]);
    expect(viewer.stats.triangles).toBe(12);
    viewer.setLayerView('both');
    expect([structure.visible, detail.visible]).toEqual([true, true]);
    expect(viewer.stats.triangles).toBe(24);
    viewer.setLayerView('structure');
    expect([structure.visible, detail.visible]).toEqual([true, false]);
    expect(viewer.layerView).toBe('structure');
  });

  it('una capa desconocida es un error explícito', async () => {
    const { viewer } = await layered();
    expect(() => viewer.setLayerView('paredes')).toThrow(/Capa desconocida/);
  });

  it('el material de la estructura solo dibuja la cara frontal: desde fuera se ve el interior', async () => {
    const { scene } = await layered();
    expect(scene.getObjectByName('structure').material.side).toBe(THREE.FrontSide);
    expect(scene.getObjectByName('detail').material.side).toBe(THREE.DoubleSide);
  });

  it('un GLB sin capas (modelo antiguo o una sola) se muestra entero y no ofrece elegir', async () => {
    const { viewer } = makeViewer();
    viewer.setModel((await parseGlb(fixtureBytes('room-mesh.glb'))).scene);
    expect(viewer.hasLayers()).toBe(false);
    viewer.setLayerView('detail');            // sin las dos capas no hace nada
    expect(viewer.stats.triangles).toBe(12);
  });

  it('al sustituir el modelo se olvidan las capas anteriores', async () => {
    const { viewer } = await layered();
    viewer.setModel((await parseGlb(fixtureBytes('room-mesh.glb'))).scene);
    expect(viewer.hasLayers()).toBe(false);
  });
});

it('alterna las fotos de Estructura con sus colores planos y libera la textura', () => {
  const { viewer } = makeViewer();
  const scene = new THREE.Group();
  const geometry = new THREE.BoxGeometry(4, 2, 3);
  const flatColor = new THREE.BufferAttribute(new Float32Array(geometry.attributes.position.count * 3).fill(0.8), 3);
  geometry.setAttribute('_flat_color', flatColor);
  const texture = new THREE.Texture();
  const dispose = vi.spyOn(texture, 'dispose');
  const photoMaterial = new THREE.MeshBasicMaterial({ map: texture });
  const structure = new THREE.Mesh(geometry, photoMaterial);
  structure.name = 'structure';
  scene.add(structure);

  viewer.setModel(scene);
  expect(viewer.hasStructurePhotos()).toBe(true);
  expect(structure.material).toBe(photoMaterial);
  viewer.setStructurePhotos(false);
  expect(structure.material.map).toBeNull();
  expect(structure.material.vertexColors).toBe(true);
  expect(geometry.attributes.color).toBe(flatColor);
  viewer.setStructurePhotos(true);
  expect(structure.material).toBe(photoMaterial);
  viewer.setStructurePhotos(false);
  viewer.clearModel();
  expect(viewer.hasStructurePhotos()).toBe(false);
  expect(dispose).toHaveBeenCalledOnce();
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
