import * as THREE from 'three';
import { ViewerError } from './errors.js';
import { pointInPolygon } from './navigation.js';

// Cada cuerpo se define en un cubo unitario. La base está en y=0.
const wood = 0xa7794e;
const metal = 0x404954;
const fabric = 0x628075;
const cushion = 0xbcc8b9;

function legs(top, color) {
  return [-0.43, 0.43].flatMap((x) => [-0.42, 0.42].map((z) => [x, top / 2, z, 0.1, top, 0.12, color]));
}

const CATALOG = {
  chair: { label: 'Silla', size: [48, 52, 85], pieces: [
    ...legs(0.47, wood), [0, 0.48, 0, 1, 0.1, 1, fabric], [0, 0.75, 0.43, 0.96, 0.5, 0.14, fabric],
  ] },
  desk: { label: 'Escritorio', size: [120, 60, 75], pieces: [
    ...legs(0.94, metal), [0, 0.96, 0, 1, 0.08, 1, wood], [0.29, 0.72, -0.05, 0.35, 0.36, 0.72, wood],
  ] },
  table: { label: 'Mesa', size: [110, 75, 75], pieces: [
    ...legs(0.94, wood), [0, 0.95, 0, 1, 0.1, 1, wood],
  ] },
  sofa: { label: 'Sofá', size: [180, 85, 80], pieces: [
    [0, 0.21, 0, 0.95, 0.42, 0.93, fabric], [0, 0.75, 0.41, 1, 0.5, 0.18, fabric],
    [-0.43, 0.5, 0, 0.14, 0.43, 1, fabric], [0.43, 0.5, 0, 0.14, 0.43, 1, fabric],
    [-0.18, 0.48, -0.05, 0.35, 0.12, 0.73, cushion], [0.18, 0.48, -0.05, 0.35, 0.12, 0.73, cushion],
  ] },
  bed: { label: 'Cama', size: [140, 190, 85], pieces: [
    [0, 0.19, 0, 1, 0.38, 1, wood], [0, 0.55, 0.45, 1, 0.9, 0.1, wood],
    [0, 0.46, -0.035, 0.96, 0.2, 0.9, cushion], [0, 0.57, -0.19, 0.96, 0.05, 0.59, fabric],
    [-0.23, 0.61, 0.24, 0.4, 0.12, 0.25, 0xe9e5dc], [0.23, 0.61, 0.24, 0.4, 0.12, 0.25, 0xe9e5dc],
  ] },
  shelf: { label: 'Estantería', size: [85, 35, 160], pieces: [
    [-0.46, 0.5, 0, 0.08, 1, 1, wood], [0.46, 0.5, 0, 0.08, 1, 1, wood],
    ...[0.04, 0.26, 0.5, 0.74, 0.96].map((y) => [0, y, 0, 1, 0.07, 1, wood]),
  ] },
};

const DIMENSIONS = ['width_m', 'depth_m', 'height_m'];
const visibleLayer = (layer) => ['structure', 'both'].includes(layer);

export class FurniturePanel {
  constructor(root, viewer, access, { embedded, save, inspect }) {
    const q = (role) => root.querySelector(`[data-role="${role}"]`);
    this.details = q('furniture');
    this.type = q('furniture-type');
    this.items = q('furniture-items');
    this.placeButton = q('furniture-place');
    this.removeButton = q('furniture-remove');
    this.saveButton = q('furniture-save');
    this.status = q('furniture-status');
    this.sizes = ['width', 'depth', 'height'].map((name) => q(`furniture-${name}`));
    this.rotation = q('furniture-rotation');
    this.viewer = viewer;
    this.access = access;
    this.save = save;
    this.inspect = inspect;
    this.embedded = embedded;
    this.canvas = viewer.renderer?.domElement;
    this.controller = new AbortController();
    this.generation = 0;
    this.ray = new THREE.Raycaster();
    this.point = new THREE.Vector3();
    this.cube = new THREE.BoxGeometry();
    this.materials = new Map();
    this.type.append(...Object.entries(CATALOG).map(([key, shape]) => new Option(shape.label, key)));
    this.type.addEventListener('change', () => this.renderSelection());
    this.items.addEventListener('change', () => this.select(this.items.value));
    this.placeButton.addEventListener('click', () => this.preparePlacement());
    this.removeButton.addEventListener('click', () => this.removeSelected());
    this.saveButton.addEventListener('click', () => this.publish());
    q('furniture-plan').addEventListener('click', () => this.plan());
    for (const control of [...this.sizes, this.rotation]) {
      control.addEventListener('change', () => this.applyDimensions());
    }
    const options = { capture: true, signal: this.controller.signal };
    this.canvas?.addEventListener('pointerdown', (event) => this.pointerDown(event), options);
    this.canvas?.addEventListener('pointermove', (event) => this.pointerMove(event), options);
    this.canvas?.addEventListener('lostpointercapture', () => { this.drag = null; }, options);
    this.load(null, null);
  }

  load(spatial, design) {
    this.group?.removeFromParent();
    this.group = new THREE.Group();
    this.group.name = 'Muebles';
    this.layout = new Map();
    this.generation += 1;
    this.editVersion = 0;
    this.revision = design?.revision ?? 0;
    const vertices = spatial?.surfaces?.find((surface) => surface.kind === 'floor')?.vertices;
    this.floor = spatial?.coordinate_system?.unit === 'm' && vertices?.length >= 3
      && vertices.every((point) => Array.isArray(point) && point.length === 3
        && point.every(Number.isFinite) && point[1] === vertices[0][1]) ? vertices : null;
    this.available = Boolean(this.floor && this.viewer.layers?.structure && design);
    this.unavailableReason = !spatial
      ? 'Carga un escaneo completado para habilitar la distribución de muebles.'
      : !this.floor
        ? 'Este resultado no incluye un piso horizontal con escala en metros. Muebles requiere suelo reconstruido y escala métrica.'
        : !this.viewer.layers?.structure
          ? 'El GLB no incluye la capa Estructura. Usa un escaneo en modo Estructura o Ambos.'
          : !design
            ? 'El backend no devolvió furniture_design. Actualiza el backend de ScanIt y vuelve a cargar el escaneo.'
            : '';
    this.waiting = this.saving = false;
    this.saveButton.disabled = false;
    this.drag = null;
    this.selected = '';
    this.status.textContent = '';
    this.details.open = false;
    if (this.available) {
      this.floorPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -this.floor[0][1]);
      this.viewer.model.add(this.group);
      for (const item of design.objects) if (Object.hasOwn(CATALOG, item.kind)) this.add(item);
    }
    this.setLayer(this.viewer.layerView);
    this.renderList();
  }

  setLayer(layer) {
    this.group.visible = visibleLayer(layer);
    this.details.hidden = this.embedded;
    const layerReady = this.group.visible;
    const enabled = this.available && layerReady;
    for (const control of [this.type, ...this.sizes, this.rotation, this.placeButton, this.removeButton, this.saveButton]) {
      control.disabled = !enabled;
    }
    this.details.querySelector('[data-role="furniture-plan"]').disabled = !this.available;
    if (!enabled) {
      this.waiting = false;
      this.status.textContent = !this.available
        ? this.unavailableReason
        : 'Selecciona Estructura o Ambos para ver y editar los muebles.';
      if (!this.available || !layerReady) this.details.open = false;
    } else if (this.status.textContent === this.unavailableReason
      || this.status.textContent === 'Selecciona Estructura o Ambos para ver y editar los muebles.') {
      this.status.textContent = '';
    }
  }

  dispose() {
    this.generation += 1;
    this.controller.abort();
    this.group.removeFromParent();
    this.cube.dispose();
    for (const material of this.materials.values()) material.dispose();
  }

  add(item) {
    const node = new THREE.Group();
    node.name = CATALOG[item.kind].label;
    node.userData.furnitureId = item.item_id;
    for (const [x, y, z, width, height, depth, color] of CATALOG[item.kind].pieces) {
      if (!this.materials.has(color)) this.materials.set(color, new THREE.MeshStandardMaterial({ color, roughness: 0.86 }));
      const mesh = new THREE.Mesh(this.cube, this.materials.get(color));
      mesh.position.set(x, y, z);
      mesh.scale.set(width, height, depth);
      node.add(mesh);
    }
    this.group.add(node);
    const entry = { item, node };
    this.layout.set(item.item_id, entry);
    this.applyTransform(entry);
  }

  applyTransform({ item, node }) {
    node.position.set(item.x, this.floor[0][1], item.z);
    node.scale.set(item.width_m, item.height_m, item.depth_m);
    node.rotation.y = THREE.MathUtils.degToRad(item.rotation_degrees);
  }

  renderList() {
    const options = Array.from(this.layout.values(), ({ item }, index) => new Option(`${CATALOG[item.kind].label} ${index + 1}`, item.item_id));
    this.items.replaceChildren(new Option('Nueva pieza', ''), ...options);
    this.items.value = this.selected;
    this.renderSelection();
  }

  renderSelection() {
    const active = this.layout.get(this.selected)?.item;
    this.type.disabled = Boolean(active);
    if (active) this.type.value = active.kind;
    const size = active ? DIMENSIONS.map((key) => Math.round(active[key] * 1000) / 10) : CATALOG[this.type.value].size;
    this.sizes.forEach((field, index) => { field.value = size[index]; });
    this.rotation.value = active?.rotation_degrees ?? 0;
    this.placeButton.textContent = active ? 'Mover al punto' : 'Colocar en el piso';
    this.removeButton.disabled = !active;
  }

  select(id) {
    this.selected = id;
    this.waiting = false;
    this.items.value = id;
    this.renderSelection();
  }

  authenticated() {
    try {
      this.access.credential();
      return true;
    } catch (error) {
      this.status.textContent = error.message;
      return false;
    }
  }

  changed() {
    this.editVersion += 1;
    this.status.textContent = 'Distribución por guardar.';
  }

  dimensions() {
    const values = this.sizes.map((field) => field.valueAsNumber / 100);
    if (values.some((value) => !Number.isFinite(value) || value <= 0)) {
      this.status.textContent = 'Introduce las tres dimensiones en centímetros.';
      return null;
    }
    const rotation = this.rotation.valueAsNumber;
    if (!Number.isFinite(rotation) || rotation < 0 || rotation >= 360) {
      this.status.textContent = 'Introduce un giro entre 0° y 359°.';
      return null;
    }
    return { width_m: values[0], depth_m: values[1], height_m: values[2], rotation_degrees: rotation };
  }

  applyDimensions() {
    const entry = this.layout.get(this.selected);
    if (!entry) return;
    if (!this.authenticated()) {
      this.renderSelection();
      return;
    }
    const dimensions = this.dimensions();
    if (!dimensions) return;
    Object.assign(entry.item, dimensions);
    this.applyTransform(entry);
    this.changed();
  }

  removeSelected() {
    if (!this.authenticated()) return;
    this.layout.get(this.selected)?.node.removeFromParent();
    this.layout.delete(this.selected);
    this.selected = '';
    this.renderList();
    this.changed();
  }

  plan() {
    this.inspect();
    this.viewer.plan();
  }

  preparePlacement() {
    if (!this.authenticated() || !this.dimensions()) return;
    this.inspect();
    this.waiting = true;
    this.status.textContent = 'Haz clic en el piso para colocar la pieza.';
  }

  project(event) {
    const rect = this.canvas.getBoundingClientRect();
    this.viewer.camera.updateMatrixWorld();
    this.ray.setFromCamera(new THREE.Vector2(
      (event.clientX - rect.left) / rect.width * 2 - 1, 1 - (event.clientY - rect.top) / rect.height * 2,
    ), this.viewer.camera);
    return this.ray.ray.intersectPlane(this.floorPlane, this.point);
  }

  pointerDown(event) {
    if (this.details.hidden || !this.details.open || event.button !== 0 || this.viewer.mode !== 'inspect') return;
    const point = this.project(event);
    if (this.waiting) {
      event.stopImmediatePropagation();
      if (!this.authenticated() || !point || !pointInPolygon(point.x, point.z, this.floor)) return;
      const dimensions = this.dimensions();
      if (!dimensions) return;
      const position = { x: point.x, z: point.z, ...dimensions };
      const existing = this.layout.get(this.selected);
      if (existing) {
        Object.assign(existing.item, position);
        this.applyTransform(existing);
      } else {
        this.selected = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('');
        this.add({ item_id: this.selected, kind: this.type.value, ...position });
        this.renderList();
      }
      this.waiting = false;
      this.changed();
      return;
    }
    this.group.updateMatrixWorld(true);
    const hit = this.ray.intersectObject(this.group, true)[0]?.object;
    if (!hit || !point || !this.authenticated()) return;
    const id = hit.parent.userData.furnitureId;
    const entry = this.layout.get(id);
    if (!entry) return;
    event.stopImmediatePropagation();
    this.select(id);
    this.drag = { id, pointerId: event.pointerId, dx: entry.item.x - point.x, dz: entry.item.z - point.z };
    this.canvas.setPointerCapture(event.pointerId);
  }

  pointerMove(event) {
    if (!this.drag || this.drag.pointerId !== event.pointerId) return;
    event.stopImmediatePropagation();
    const point = this.project(event);
    if (!point) return;
    const x = point.x + this.drag.dx;
    const z = point.z + this.drag.dz;
    if (!pointInPolygon(x, z, this.floor)) return;
    const entry = this.layout.get(this.drag.id);
    if (!entry) return;
    Object.assign(entry.item, { x, z });
    this.applyTransform(entry);
    this.changed();
  }

  async publish() {
    if (this.saving || !this.authenticated()) return;
    const generation = this.generation;
    const editVersion = this.editVersion;
    this.saving = this.saveButton.disabled = true;
    this.status.textContent = 'Guardando distribución…';
    try {
      const design = await this.save(this.revision, Array.from(this.layout.values(), ({ item }) => item));
      if (generation !== this.generation) return;
      this.revision = design.revision;
      this.status.textContent = editVersion === this.editVersion ? 'Distribución guardada.' : 'Hay cambios nuevos por guardar.';
    } catch (error) {
      if (generation === this.generation) this.status.textContent = error.message;
    } finally {
      if (generation === this.generation) this.saving = this.saveButton.disabled = false;
    }
  }
}

export async function saveFurniture({ apiBaseUrl, scanId, jobId, revision, objects, fetchImpl, signal, token }) {
  let response;
  try {
    response = await fetchImpl(`${apiBaseUrl}/scans/${scanId}/furniture`, {
      method: 'PUT', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_id: jobId, revision, objects }), credentials: 'omit', cache: 'no-store', signal,
    });
  } catch {
    throw new ViewerError('FURNITURE_SAVE_UNREACHABLE', 'No se pudo conectar con el backend.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || !Number.isSafeInteger(data.revision)) {
    throw new ViewerError(data?.error_code ?? 'FURNITURE_SAVE_FAILED', data?.message ?? 'No se pudo guardar la distribución.');
  }
  return data;
}
