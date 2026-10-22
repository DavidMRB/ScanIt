import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { ViewerError } from './errors.js';

const BACKGROUND = 0x14181f;
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_PX = 30;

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

  /** Un fotograma: actualiza los controles (amortiguación) y dibuja. */
  renderFrame() {
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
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
    this.stats = collectStats(object);
    this.frame();
  }

  clearModel() {
    if (!this.model) return;
    this.scene.remove(this.model);
    disposeObject(this.model);
    this.model = null;
    this.stats = { primitive: 'none', vertices: 0, triangles: 0, points: 0 };
  }

  /** Encuadra el modelo completo (también sirve como "reencuadrar"). */
  frame() {
    if (!this.model) return;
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
  root.traverse((child) => {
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
