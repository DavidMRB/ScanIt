import * as THREE from 'three';
import { formatDistance } from './measurements.js';

const TAP_MAX_PIXELS = 8;
const TAP_MAX_MS = 600;
const SNAP_PIXELS = 18;

/**
 * Herramienta de medición por puntos: toca (o hace clic) en dos lugares del modelo y devuelve la
 * distancia. Un punto se "imanta" a la esquina detectada (`measurement_points`) más cercana en
 * pantalla, para que medir esquinas sea preciso.
 *
 * La distancia se calcula en las unidades del modelo y se presenta con su estado métrico:
 * con `unit = arbitrary_unit` es "u.a." y nunca se expresa como metros. No se guarda nada ni
 * se registra `M_real` (el contrato de la API no tiene ese paso desde el visor).
 */
export class PointMeasureTool {
  /**
   * @param {object} options
   * @param {() => THREE.Object3D | null} options.getModel
   * @param {THREE.Camera} options.camera
   * @param {HTMLElement} options.element
   * @param {Array<{ id: string, position: number[] }>} [options.snapPoints]
   * @param {{ unit: string, metricStatus: string }} options.scale
   * @param {(state: object) => void} options.onChange
   */
  constructor({ getModel, camera, element, snapPoints = [], scale, onChange }) {
    this.getModel = getModel;
    this.camera = camera;
    this.element = element;
    this.snapPoints = snapPoints.map((p) => ({ id: p.id, position: new THREE.Vector3(...p.position) }));
    this.scale = scale;
    this.onChange = onChange;
    this.raycaster = new THREE.Raycaster();
    this.enabled = false;
    /** @type {Array<{ position: THREE.Vector3, snapId: string | null }>} */
    this.points = [];
    this._down = null;
    this._onDown = (event) => {
      this._down = { id: event.pointerId, x: event.clientX, y: event.clientY, time: event.timeStamp };
    };
    this._onUp = (event) => {
      const down = this._down;
      this._down = null;
      if (!down || down.id !== event.pointerId) return;
      const moved = Math.hypot(event.clientX - down.x, event.clientY - down.y);
      // Un arrastre (órbita) no es una medición: solo un toque corto y quieto.
      if (moved <= TAP_MAX_PIXELS && event.timeStamp - down.time <= TAP_MAX_MS) this.tap(event.clientX, event.clientY);
    };
  }

  enable() {
    if (this.enabled) return;
    this.enabled = true;
    this.element.addEventListener('pointerdown', this._onDown);
    this.element.addEventListener('pointerup', this._onUp);
  }

  disable() {
    if (!this.enabled) return;
    this.enabled = false;
    this.element.removeEventListener('pointerdown', this._onDown);
    this.element.removeEventListener('pointerup', this._onUp);
    this._down = null;
  }

  reset() {
    this.points = [];
    this.onChange(this.state());
  }

  /** Estado para la interfaz y la superposición. */
  state() {
    const [a, b] = this.points;
    const distance = a && b ? a.position.distanceTo(b.position) : null;
    return {
      points: this.points.map((p) => ({ position: p.position.toArray(), snapId: p.snapId })),
      distance,
      unit: this.scale.unit,
      metricStatus: this.scale.metricStatus,
      text: distance === null ? null : this._text(distance),
    };
  }

  _text(distance) {
    const value = formatDistance(distance, this.scale.unit);
    if (this.scale.unit !== 'm') return `${value} (sin escala)`;
    return this.scale.metricStatus === 'approximate' ? `${value} (aprox.)` : value;
  }

  /**
   * Procesa un toque en coordenadas de pantalla. Con dos puntos ya fijados, el siguiente toque
   * empieza una medición nueva.
   * @returns {boolean} si se fijó un punto
   */
  tap(clientX, clientY) {
    const hit = this.pick(clientX, clientY);
    if (!hit) return false;
    if (this.points.length >= 2) this.points = [];
    this.points.push(hit);
    this.onChange(this.state());
    return true;
  }

  /** Punto 3D bajo la pantalla (imantado a una esquina cercana), o `null` si no hay modelo ahí. */
  pick(clientX, clientY) {
    const model = this.getModel();
    if (!model) return null;
    const rect = this.element.getBoundingClientRect();
    const width = rect.width || 1;
    const height = rect.height || 1;
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    this.raycaster.setFromCamera(new THREE.Vector2((x / width) * 2 - 1, -(y / height) * 2 + 1), this.camera);
    const radius = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere()).radius;
    this.raycaster.params.Points.threshold = Math.max(radius * 0.01, 1e-4);
    // `intersectObject` no mira `visible`: se descartan los impactos en capas ocultas.
    const hit = this.raycaster.intersectObject(model, true).find((candidate) => isShown(candidate.object));

    // Imán: la esquina más cercana en pantalla, aunque el rayo no toque exactamente geometría.
    let snap = null;
    let best = SNAP_PIXELS;
    const projected = new THREE.Vector3();
    for (const point of this.snapPoints) {
      projected.copy(point.position).project(this.camera);
      if (projected.z < -1 || projected.z > 1) continue;
      const distance = Math.hypot(((projected.x + 1) / 2) * width - x, ((1 - projected.y) / 2) * height - y);
      if (distance < best) {
        best = distance;
        snap = point;
      }
    }
    if (snap) return { position: snap.position.clone(), snapId: snap.id };
    return hit ? { position: hit.point.clone(), snapId: null } : null;
  }
}

/** @param {THREE.Object3D | null} object  `true` si el objeto y todos sus ascendientes son visibles. */
function isShown(object) {
  for (let node = object; node; node = node.parent) {
    if (!node.visible) return false;
  }
  return true;
}
