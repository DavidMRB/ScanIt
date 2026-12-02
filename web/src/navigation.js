import * as THREE from 'three';

/**
 * Navegación virtual (modo recorrido) y límites básicos (Task 015).
 *
 * Las posiciones se expresan en el sistema del modelo (`scanit-right-handed-y-up`),
 * también cuando sus unidades son arbitrarias.
 */

/** Altura de los ojos en metros (modelos con escala métrica). */
export const EYE_HEIGHT_METERS = 1.6;
/** Proporción de la altura de la habitación (modelos sin escala: unidades arbitrarias). */
export const EYE_HEIGHT_RATIO = 0.64;
const WALK_SECONDS_TO_CROSS = 6;   // atravesar la habitación en línea recta tarda ~6 s
const MARGIN_RATIO = 0.03;         // margen con las paredes, relativo a la extensión
const MAX_PITCH = THREE.MathUtils.degToRad(80);

/** ¿Está (x, z) dentro del polígono (lista de [x, y, z])? Regla de paridad. */
export function pointInPolygon(x, z, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i, i += 1) {
    const [xi, , zi] = polygon[i];
    const [xj, , zj] = polygon[j];
    if (zi > z !== zj > z && x < ((xj - xi) * (z - zi)) / (zj - zi) + xi) inside = !inside;
  }
  return inside;
}

function distanceToSegment(px, pz, a, b) {
  const dx = b[0] - a[0];
  const dz = b[2] - a[2];
  const lengthSquared = dx * dx + dz * dz;
  const t = lengthSquared === 0 ? 0 : Math.max(0, Math.min(1, ((px - a[0]) * dx + (pz - a[2]) * dz) / lengthSquared));
  return Math.hypot(px - (a[0] + t * dx), pz - (a[2] + t * dz));
}

/**
 * Altura de los ojos: 1,6 m con escala métrica; si no, una proporción de la altura de la
 * habitación. Nunca por encima del techo.
 * @param {{ unit: string, roomHeight: number }} options
 */
export function eyeHeightFor({ unit, roomHeight }) {
  const preferred = unit === 'm' ? EYE_HEIGHT_METERS : roomHeight * EYE_HEIGHT_RATIO;
  return Math.min(preferred, roomHeight * 0.9);
}

/**
 * Límites del recorrido: el suelo detectado (polígono) o, si no hay, el recinto de `bounds`.
 * Las posiciones se mantienen a un margen de las paredes.
 */
export class WalkLimits {
  /**
   * @param {{ min: number[], max: number[] }} bounds
   * @param {number[][] | null} floorPolygon
   */
  constructor(bounds, floorPolygon = null) {
    this.bounds = bounds;
    this.floorPolygon = floorPolygon && floorPolygon.length >= 3 ? floorPolygon : null;
    const extent = Math.hypot(bounds.max[0] - bounds.min[0], bounds.max[2] - bounds.min[2]);
    this.margin = extent * MARGIN_RATIO;
  }

  /** ¿Se puede estar en (x, z)? */
  contains(x, z) {
    const { min, max } = this.bounds;
    if (x < min[0] + this.margin || x > max[0] - this.margin || z < min[2] + this.margin || z > max[2] - this.margin) return false;
    if (!this.floorPolygon) return true;
    if (!pointInPolygon(x, z, this.floorPolygon)) return false;
    for (let i = 0, j = this.floorPolygon.length - 1; i < this.floorPolygon.length; j = i, i += 1) {
      if (distanceToSegment(x, z, this.floorPolygon[j], this.floorPolygon[i]) < this.margin) return false;
    }
    return true;
  }

  /**
   * Resuelve un movimiento: si el destino es válido, va allí; si no, intenta deslizarse a lo
   * largo de cada eje; si tampoco, se queda. Así no se atraviesan paredes ni se sale del suelo.
   * @returns {[number, number]}
   */
  resolve(fromX, fromZ, toX, toZ) {
    if (this.contains(toX, toZ)) return [toX, toZ];
    if (this.contains(toX, fromZ)) return [toX, fromZ];
    if (this.contains(fromX, toZ)) return [fromX, toZ];
    return [fromX, fromZ];
  }

  /**
   * Punto de partida: el centroide del suelo si es transitable; si no, el punto transitable más
   * alejado de las paredes (búsqueda en rejilla), que cubre habitaciones en L o con huecos.
   */
  startPoint() {
    const { min, max } = this.bounds;
    const center = [(min[0] + max[0]) / 2, (min[2] + max[2]) / 2];
    const candidates = [];
    if (this.floorPolygon) {
      const n = this.floorPolygon.length;
      candidates.push([this.floorPolygon.reduce((sum, p) => sum + p[0], 0) / n, this.floorPolygon.reduce((sum, p) => sum + p[2], 0) / n]);
    }
    candidates.push(center);
    for (const [x, z] of candidates) if (this.contains(x, z)) return [x, z];

    let best = null;
    let bestClearance = -1;
    const steps = 24;
    for (let i = 0; i <= steps; i += 1) {
      for (let j = 0; j <= steps; j += 1) {
        const x = min[0] + ((max[0] - min[0]) * i) / steps;
        const z = min[2] + ((max[2] - min[2]) * j) / steps;
        if (!this.contains(x, z)) continue;
        const clearance = this._clearance(x, z);
        if (clearance > bestClearance) {
          bestClearance = clearance;
          best = [x, z];
        }
      }
    }
    // Sin ningún punto transitable (habitación diminuta o degenerada): el centro, sin límites reales.
    return best ?? center;
  }

  /** Distancia a la pared más cercana (suelo o recinto). */
  _clearance(x, z) {
    const { min, max } = this.bounds;
    let clearance = Math.min(x - min[0], max[0] - x, z - min[2], max[2] - z);
    if (this.floorPolygon) {
      for (let i = 0, j = this.floorPolygon.length - 1; i < this.floorPolygon.length; j = i, i += 1) {
        clearance = Math.min(clearance, distanceToSegment(x, z, this.floorPolygon[j], this.floorPolygon[i]));
      }
    }
    return clearance;
  }
}

/**
 * Cámara en primera persona. Entrada: teclado (WASD / flechas), un eje virtual (joystick táctil)
 * y arrastrar para mirar. Se mueve en el plano del suelo, a la altura de los ojos.
 */
export class WalkController {
  /**
   * @param {THREE.PerspectiveCamera} camera
   * @param {HTMLElement} element  superficie en la que se arrastra para mirar
   */
  constructor(camera, element) {
    this.camera = camera;
    this.element = element;
    this.active = false;
    this.yaw = 0;
    this.pitch = 0;
    this.forward = 0;
    this.strafe = 0;
    this.keys = new Set();
    this.limits = null;
    this.eyeHeight = 1;
    this.speed = 1;
    this._look = null;
    this._onKeyDown = (event) => this._key(event, true);
    this._onKeyUp = (event) => this._key(event, false);
    this._onPointerDown = (event) => {
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      this._look = { id: event.pointerId, x: event.clientX, y: event.clientY };
      element.setPointerCapture?.(event.pointerId);
    };
    this._onPointerMove = (event) => {
      if (!this._look || this._look.id !== event.pointerId) return;
      this.look(event.clientX - this._look.x, event.clientY - this._look.y);
      this._look.x = event.clientX;
      this._look.y = event.clientY;
    };
    this._onPointerUp = (event) => {
      if (this._look?.id === event.pointerId) this._look = null;
    };
  }

  /**
   * @param {WalkLimits} limits
   * @param {{ eyeHeight: number, roomExtent: number }} options
   */
  configure(limits, { eyeHeight, roomExtent }) {
    this.limits = limits;
    this.speed = roomExtent / WALK_SECONDS_TO_CROSS;
    this.setEyeHeight(eyeHeight);
    if (this.active && !limits.contains(this.camera.position.x, this.camera.position.z)) {
      const [x, z] = limits.startPoint();
      this.camera.position.set(x, eyeHeight, z);
    }
  }

  setEyeHeight(eyeHeight) {
    this.eyeHeight = eyeHeight;
    if (this.active) this.camera.position.y = eyeHeight;
  }

  enter(limits, options) {
    this.configure(limits, options);
    const [x, z] = limits.startPoint();
    this.camera.position.set(x, this.eyeHeight, z);
    this.yaw = 0;         // yaw 0 mira hacia -z (convención del resultado: el avance de la cámara es -z)
    this.pitch = 0;
    this._applyRotation();
    this.active = true;
    window.addEventListener('keydown', this._onKeyDown);
    window.addEventListener('keyup', this._onKeyUp);
    this.element.addEventListener('pointerdown', this._onPointerDown);
    this.element.addEventListener('pointermove', this._onPointerMove);
    this.element.addEventListener('pointerup', this._onPointerUp);
    this.element.addEventListener('pointercancel', this._onPointerUp);
  }

  leave() {
    this.active = false;
    this.keys.clear();
    this.forward = 0;
    this.strafe = 0;
    this._look = null;
    window.removeEventListener('keydown', this._onKeyDown);
    window.removeEventListener('keyup', this._onKeyUp);
    this.element.removeEventListener('pointerdown', this._onPointerDown);
    this.element.removeEventListener('pointermove', this._onPointerMove);
    this.element.removeEventListener('pointerup', this._onPointerUp);
    this.element.removeEventListener('pointercancel', this._onPointerUp);
  }

  _key(event, pressed) {
    const name = { KeyW: 'f', ArrowUp: 'f', KeyS: 'b', ArrowDown: 'b', KeyA: 'l', ArrowLeft: 'l', KeyD: 'r', ArrowRight: 'r' }[event.code];
    if (!name) return;
    if (event.target?.closest?.('input, textarea, select, [contenteditable]')) {
      if (!pressed) this.keys.delete(name);
      return;
    }
    if (pressed) this.keys.add(name);
    else this.keys.delete(name);
    event.preventDefault?.();
  }

  /** Eje virtual (joystick): `forward` y `strafe` en [-1, 1]. */
  setAxis(forward, strafe) {
    this.forward = Math.max(-1, Math.min(1, forward));
    this.strafe = Math.max(-1, Math.min(1, strafe));
  }

  /** Gira la vista (píxeles de arrastre). */
  look(dx, dy) {
    this.yaw -= dx * 0.005;
    this.pitch = Math.max(-MAX_PITCH, Math.min(MAX_PITCH, this.pitch - dy * 0.005));
    this._applyRotation();
  }

  _applyRotation() {
    this.camera.rotation.set(this.pitch, this.yaw, 0, 'YXZ');
  }

  /** Avanza `dt` segundos respetando los límites. */
  update(dt) {
    if (!this.active || !this.limits) return;
    const forward = this.forward + (this.keys.has('f') ? 1 : 0) - (this.keys.has('b') ? 1 : 0);
    const strafe = this.strafe + (this.keys.has('r') ? 1 : 0) - (this.keys.has('l') ? 1 : 0);
    const length = Math.hypot(forward, strafe);
    if (length === 0) return;
    const scale = (this.speed * dt) / Math.max(length, 1);
    // yaw = 0 mira hacia -z; la derecha de la cámara es +x cuando yaw = 0.
    const sin = Math.sin(this.yaw);
    const cos = Math.cos(this.yaw);
    const dx = (-sin * forward + cos * strafe) * scale;
    const dz = (-cos * forward - sin * strafe) * scale;
    const [x, z] = this.limits.resolve(this.camera.position.x, this.camera.position.z, this.camera.position.x + dx, this.camera.position.z + dz);
    this.camera.position.set(x, this.eyeHeight, z);
  }
}

/**
 * Límites de la inspección: el punto al que mira la órbita no sale del recinto ampliado. Devuelve
 * cuánto hubo que moverlo, para desplazar la cámara igual.
 * @param {THREE.Vector3} target
 * @param {THREE.Box3} box
 */
export function clampTarget(target, box) {
  const clamped = target.clone().clamp(box.min, box.max);
  return clamped.sub(target);
}
