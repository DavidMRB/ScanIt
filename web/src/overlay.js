import * as THREE from 'three';
import { describeMeasurement } from './measurements.js';

const COLORS = {
  validated: 0x4cc38a,
  approximate: 0xf0b429,
  unscaled: 0xff6b6b,
  user: 0x5aa9ff,
};

/**
 * Mediciones sobre el modelo: puntos, líneas y etiquetas con su valor, su error (si lo hay)
 * y su estado métrico. Las líneas y puntos son geometría Three.js (visibles a través de las
 * paredes); las etiquetas son elementos DOM proyectados cada fotograma, escritos con
 * `textContent` (nada del backend se interpreta como HTML).
 *
 * Las mediciones del backend y la del usuario comparten el mismo mecanismo.
 */
export class MeasurementOverlay {
  /**
   * @param {{ scene: THREE.Scene, camera: THREE.Camera, container: HTMLElement, radius: () => number }} options
   *   `radius`: tamaño del modelo, para dimensionar los puntos.
   */
  constructor({ scene, camera, container, radius }) {
    this.scene = scene;
    this.camera = camera;
    this.radius = radius;
    this.group = new THREE.Group();
    this.group.name = 'measurement-overlay';
    scene.add(this.group);
    this.layer = document.createElement('div');
    this.layer.className = 'labels';
    this.layer.dataset.role = 'labels';
    container.appendChild(this.layer);
    /** @type {Map<string, { object: THREE.Group, label: HTMLElement, mid: THREE.Vector3, color: number, status: string }>} */
    this.items = new Map();
    this.visible = true;
    this.selectedId = null;
    this._v = new THREE.Vector3();
  }

  /**
   * Añade una medición (backend o del usuario).
   * @param {{ id: string, start: number[], end: number[], text: string, status: string, kind?: 'backend'|'user' }} item
   */
  add({ id, start, end, text, status, kind = 'backend' }) {
    this.remove(id);
    const color = kind === 'user' ? COLORS.user : COLORS[status] ?? COLORS.unscaled;
    const a = new THREE.Vector3(...start);
    const b = new THREE.Vector3(...end);
    const object = new THREE.Group();
    object.name = id;

    const material = new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true });
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), material);
    line.renderOrder = 10;
    object.add(line);
    const size = Math.max(this.radius() * 0.012, 1e-4);
    for (const point of [a, b]) {
      const marker = new THREE.Mesh(
        new THREE.SphereGeometry(size, 12, 8),
        new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true }),
      );
      marker.position.copy(point);
      marker.renderOrder = 11;
      object.add(marker);
    }
    object.visible = this.visible;
    this.group.add(object);

    const label = document.createElement('div');
    label.className = `label label-${status}${kind === 'user' ? ' label-user' : ''}`;
    label.dataset.measurement = id;
    label.dataset.status = status;
    label.textContent = text;
    label.hidden = !this.visible;
    this.layer.appendChild(label);
    this.items.set(id, { object, label, mid: a.clone().add(b).multiplyScalar(0.5), color, status });
  }

  /** @param {import('./measurements.js').OverlayMeasurement} m */
  addMeasurement(m) {
    if (!m.points) return false;
    this.add({ id: m.id, start: m.points.start, end: m.points.end, text: describeMeasurement(m).tag, status: m.metricStatus });
    return true;
  }

  remove(id) {
    const item = this.items.get(id);
    if (!item) return;
    this.group.remove(item.object);
    item.object.traverse((o) => {
      o.geometry?.dispose();
      o.material?.dispose();
    });
    item.label.remove();
    this.items.delete(id);
  }

  clear() {
    for (const id of [...this.items.keys()]) this.remove(id);
    this.selectedId = null;
  }

  setVisible(visible) {
    this.visible = visible;
    for (const { object, label } of this.items.values()) {
      object.visible = visible;
      label.hidden = !visible;
    }
  }

  /** Resalta una medición (y atenúa el resto). */
  select(id) {
    this.selectedId = this.items.has(id) ? id : null;
    for (const [key, item] of this.items) {
      const selected = key === this.selectedId;
      item.label.classList.toggle('selected', selected);
      item.object.scale.setScalar(1);
      item.object.children.forEach((child) => {
        if (child.material) child.material.opacity = this.selectedId && !selected ? 0.35 : 1;
      });
    }
  }

  /** Punto medio de una medición (para enfocar la cámara). */
  midpoint(id) {
    return this.items.get(id)?.mid.clone() ?? null;
  }

  /** Coloca cada etiqueta sobre su medición (se llama en cada fotograma). */
  update(width, height) {
    if (!this.visible) return;
    for (const { mid, label } of this.items.values()) {
      this._v.copy(mid).project(this.camera);
      const visible = this._v.z > -1 && this._v.z < 1 && Math.abs(this._v.x) <= 1.1 && Math.abs(this._v.y) <= 1.1;
      label.style.display = visible ? '' : 'none';
      if (visible) {
        label.style.transform = `translate(-50%, -100%) translate(${((this._v.x + 1) / 2) * width}px, ${((1 - this._v.y) / 2) * height}px)`;
      }
    }
  }

  dispose() {
    this.clear();
    this.scene.remove(this.group);
    this.layer.remove();
  }
}
