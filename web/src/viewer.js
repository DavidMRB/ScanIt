import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { ViewerError } from './errors.js';
import { WalkController, WalkLimits, clampTarget, eyeHeightFor } from './navigation.js';

const BACKGROUND = 0x14181f;
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_PX = 30;
const WALK_FOV = 70;
const INSPECT_FOV = 50;
const INSPECT_MARGIN = 0.25;   // la órbita puede alejarse un 25 % de la extensión fuera del recinto

/** Renderer real; las pruebas inyectan uno falso (no hay WebGL en jsdom). */
function createWebGLRenderer() {
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(globalThis.devicePixelRatio || 1, 2));
  return renderer;
}

/**
 * Visor Three.js: escena, cámara, luces, órbita/zoom/pan y encuadre automático.
 * No conoce el backend ni el almacenamiento: recibe un `Object3D` ya cargado.
 */
export class ModelViewer {
  /**
   * @param {HTMLElement} container
   * @param {{ createRenderer?: () => any }} [options]
   */
  constructor(container, { createRenderer = createWebGLRenderer } = {}) {
    this.container = container;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(BACKGROUND);
    this.camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);

    // Los materiales de fotogrametría del backend son `unlit` (el color ya trae la
    // iluminación de la captura); estas luces solo afectan a materiales con sombreado.
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x3a4250, 1.4));
    const sun = new THREE.DirectionalLight(0xffffff, 1.2);
    sun.position.set(3, 6, 4);
    this.scene.add(sun);

    this.renderer = createRenderer();
    container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.screenSpacePanning = true;   // el pan se mueve en el plano de la pantalla
    this.controls.zoomToCursor = true;
    // Táctil: un dedo gira; dos dedos hacen zoom (pellizco) y desplazan.
    this.controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
    this._bindDoubleTap(this.renderer.domElement);

    /** @type {THREE.Object3D | null} */
    this.model = null;
    /** @type {{ structure: THREE.Object3D | null, detail: THREE.Object3D | null } | null} */
    this.layers = null;
    this.layerView = 'all';
    /** Modo de navegación: `inspect` (órbita), `walk` (recorrido) o `measure` (órbita + medir). */
    this.mode = 'inspect';
    this.walk = new WalkController(this.camera, this.renderer.domElement);
    this.navigation = null;
    this._saved = null;
    this._frameCallbacks = new Set();
    this._lastTime = null;
    this.stats = { primitive: 'none', vertices: 0, triangles: 0, points: 0 };

    this.resize();
    this._observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => this.resize()) : null;
    this._observer?.observe(container);
    this.renderer.setAnimationLoop(() => this.renderFrame());
  }

  /** Doble toque (dos toques seguidos y cercanos) = reencuadrar el modelo. */
  _bindDoubleTap(element) {
    let last = null;
    element.addEventListener('pointerup', (event) => {
      if (event.pointerType !== 'touch') return;
      const now = event.timeStamp;
      if (last && now - last.time < DOUBLE_TAP_MS && Math.hypot(event.clientX - last.x, event.clientY - last.y) < DOUBLE_TAP_PX) {
        last = null;
        this.frame();
      } else {
        last = { time: now, x: event.clientX, y: event.clientY };
      }
    });
  }

  /** Registra una función que se ejecuta en cada fotograma, tras mover la cámara (etiquetas, etc.). */
  onFrame(callback) {
    this._frameCallbacks.add(callback);
    return () => this._frameCallbacks.delete(callback);
  }

  /** Un fotograma: mueve la cámara según el modo, aplica los límites y dibuja. */
  renderFrame(now = globalThis.performance?.now?.() ?? 0) {
    const dt = this._lastTime === null ? 0 : Math.min((now - this._lastTime) / 1000, 0.1);
    this._lastTime = now;
    if (this.mode === 'walk') {
      this.walk.update(dt);
    } else {
      this.controls.update();
      this._enforceInspectLimits();
    }
    for (const callback of this._frameCallbacks) callback();
    this.renderer.render(this.scene, this.camera);
  }

  /** Radio del modelo (para dimensionar puntos y velocidades). */
  radius() {
    if (!this.model) return 1;
    return new THREE.Box3().setFromObject(this.model).getBoundingSphere(new THREE.Sphere()).radius;
  }

  /**
   * Límites de navegación. `bounds` y `floorPolygon` vienen de `spatial_result`; `unit`
   * decide la altura de los ojos (1,6 m con escala métrica; proporcional sin ella).
   * @param {{ bounds: { min: number[], max: number[] }, floorPolygon?: number[][] | null, unit: string }} navigation
   */
  setNavigation({ bounds, floorPolygon = null, unit }) {
    const min = new THREE.Vector3(...bounds.min);
    const max = new THREE.Vector3(...bounds.max);
    const extent = min.distanceTo(max);
    this.navigation = {
      limits: new WalkLimits(bounds, floorPolygon),
      unit,
      roomHeight: Math.max(bounds.max[1] - bounds.min[1], 1e-6),
      extent,
      inspectBox: new THREE.Box3(min.clone().subScalar(extent * INSPECT_MARGIN), max.clone().addScalar(extent * INSPECT_MARGIN)),
    };
  }

  _enforceInspectLimits() {
    if (!this.navigation) return;
    const delta = clampTarget(this.controls.target, this.navigation.inspectBox);
    if (delta.lengthSq() > 0) {
      this.controls.target.add(delta);
      this.camera.position.add(delta);
    }
  }

  /**
   * Cambia de modo. `walk` coloca la cámara dentro de la habitación, a la altura de los ojos y
   * dentro de los límites; al salir se restaura la vista de inspección anterior.
   * @param {'inspect'|'walk'|'measure'} mode
   */
  setMode(mode) {
    if (!['inspect', 'walk', 'measure'].includes(mode)) throw new ViewerError('INVALID_MODE', `Modo desconocido: ${mode}`);
    if (mode === this.mode) return;
    if (this.mode === 'walk') this._leaveWalk();
    if (mode === 'walk') this._enterWalk();
    this.mode = mode;
  }

  _enterWalk() {
    if (!this.model || !this.navigation) throw new ViewerError('NO_MODEL', 'No hay un modelo cargado para recorrer.');
    this._saved = { position: this.camera.position.clone(), target: this.controls.target.clone(), near: this.camera.near, far: this.camera.far };
    this.controls.enabled = false;
    const { limits, unit, roomHeight, extent } = this.navigation;
    this.camera.fov = WALK_FOV;
    this.camera.near = Math.max(extent * 0.002, 1e-6);
    this.camera.far = extent * 10;
    this.camera.updateProjectionMatrix();
    this.walk.enter(limits, { eyeHeight: eyeHeightFor({ unit, roomHeight }) + limits.bounds.min[1], roomExtent: extent });
  }

  _leaveWalk() {
    this.walk.leave();
    this.controls.enabled = true;
    this.camera.fov = INSPECT_FOV;
    if (this._saved) {
      this.camera.position.copy(this._saved.position);
      this.camera.near = this._saved.near;
      this.camera.far = this._saved.far;
      this.controls.target.copy(this._saved.target);
    }
    this.camera.rotation.set(0, 0, 0);
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  resize() {
    const width = Math.max(this.container.clientWidth, 1);
    const height = Math.max(this.container.clientHeight, 1);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  /**
   * Sustituye el modelo y lo encuadra. Lanza `EMPTY_MODEL` si no tiene geometría.
   * @param {THREE.Object3D} object
   */
  setModel(object) {
    const box = new THREE.Box3().setFromObject(object);
    if (box.isEmpty() || !Number.isFinite(box.min.x + box.max.x + box.min.y + box.max.y + box.min.z + box.max.z)) {
      disposeObject(object);
      throw new ViewerError('EMPTY_MODEL', 'El modelo no contiene geometría visible.');
    }
    this.clearModel();
    this.model = object;
    this.scene.add(object);
    this._initLayers(object);
    this.stats = collectStats(object);
    // Límites por defecto: la caja del modelo. El resultado (`spatial_result`) los afina con `setNavigation`.
    this.setNavigation({ bounds: { min: box.min.toArray(), max: box.max.toArray() }, unit: 'arbitrary_unit' });
    this.frame();
  }

  /**
   * Capas con nombre del GLB ("structure" = habitación cerrada, "detail" = malla densa). Con las dos, la
   * vista inicial es solo la estructura; con una sola (o con un GLB antiguo sin capas), se muestra todo.
   * @param {THREE.Object3D} object
   */
  _initLayers(object) {
    const structure = object.getObjectByName('structure') ?? null;
    const detail = object.getObjectByName('detail') ?? null;
    this.layers = { structure, detail };
    this.layerView = structure && detail ? 'structure' : structure ? 'structure' : detail ? 'detail' : 'all';
    if (structure && detail) {
      structure.visible = true;
      detail.visible = false;
    }
  }

  /** `true` si el modelo trae las dos capas y tiene sentido elegir entre ellas. */
  hasLayers() {
    return Boolean(this.layers?.structure && this.layers?.detail);
  }

  /**
   * Elige qué capas se ven: `structure`, `detail` o `both`. No hace nada sin las dos capas.
   * @param {'structure' | 'detail' | 'both'} view
   */
  setLayerView(view) {
    if (!this.hasLayers()) return;
    if (!['structure', 'detail', 'both'].includes(view)) throw new ViewerError('INVALID_LAYER', `Capa desconocida: ${view}`);
    this.layers.structure.visible = view !== 'detail';
    this.layers.detail.visible = view !== 'structure';
    this.layerView = view;
    this.stats = collectStats(this.model);
  }

  clearModel() {
    if (!this.model) return;
    if (this.mode === 'walk') this.setMode('inspect');
    this.scene.remove(this.model);
    disposeObject(this.model);
    this.model = null;
    this.layers = null;
    this.layerView = 'all';
    this.stats = { primitive: 'none', vertices: 0, triangles: 0, points: 0 };
  }

  /** Centra la órbita en un punto sin cambiar la distancia (p. ej. al elegir una medición). */
  focusOn(point) {
    const delta = point.clone().sub(this.controls.target);
    this.controls.target.add(delta);
    this.camera.position.add(delta);
    this.controls.update();
  }

  /** Encuadra el modelo completo (también sirve como "reencuadrar"). */
  frame() {
    if (!this.model) return;
    if (this.mode === 'walk') {
      // En el recorrido, "reencuadrar" vuelve al punto de partida.
      const { limits, unit, roomHeight, extent } = this.navigation;
      this.walk.leave();
      this.walk.enter(limits, { eyeHeight: eyeHeightFor({ unit, roomHeight }) + limits.bounds.min[1], roomExtent: extent });
      return;
    }
    const box = new THREE.Box3().setFromObject(this.model);
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const radius = Math.max(sphere.radius, 1e-6);
    const vertical = THREE.MathUtils.degToRad(this.camera.fov) / 2;
    const horizontal = Math.atan(Math.tan(vertical) * this.camera.aspect);
    const distance = (radius / Math.sin(Math.min(vertical, horizontal))) * 1.1;

    const direction = new THREE.Vector3(1, 0.7, 1).normalize();
    this.camera.position.copy(sphere.center).addScaledVector(direction, distance);
    this.camera.near = Math.max(distance / 1000, 1e-6);
    this.camera.far = distance * 50;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(sphere.center);
    this.controls.minDistance = radius * 0.02;
    this.controls.maxDistance = distance * 10;
    this.controls.update();

    // Nube de puntos: tamaño proporcional al modelo (si no, sería invisible o enorme).
    this.model.traverse((child) => {
      if (child.isPoints) {
        child.material.size = (radius * 2) / 400;
        child.material.sizeAttenuation = true;
        child.material.needsUpdate = true;
      }
    });
  }

  dispose() {
    this.walk.leave();
    this._frameCallbacks.clear();
    this._observer?.disconnect();
    this.renderer.setAnimationLoop(null);
    this.clearModel();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}

/** @param {THREE.Object3D} root */
function collectStats(root) {
  const stats = { primitive: 'none', vertices: 0, triangles: 0, points: 0 };
  let meshes = 0;
  let clouds = 0;
  root.traverseVisible((child) => {
    const position = child.geometry?.attributes?.position;
    if (!position) return;
    if (child.isPoints) {
      clouds += 1;
      stats.points += position.count;
    } else if (child.isMesh) {
      meshes += 1;
      stats.vertices += position.count;
      stats.triangles += (child.geometry.index ? child.geometry.index.count : position.count) / 3;
    }
  });
  stats.primitive = meshes && clouds ? 'mixed' : meshes ? 'mesh' : clouds ? 'points' : 'none';
  return stats;
}

/** @param {THREE.Object3D} root */
function disposeObject(root) {
  root.traverse((child) => {
    child.geometry?.dispose?.();
    const materials = Array.isArray(child.material) ? child.material : child.material ? [child.material] : [];
    for (const material of materials) material.dispose?.();
  });
}
