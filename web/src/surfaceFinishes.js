import * as THREE from 'three';
import { planCoordinates, roomAxes } from './roomAxes.js';

export const FINISHES = {
  plaster: { label: 'Estuco', width: 0.5, height: 0.5 },
  concrete: { label: 'Concreto', width: 0.8, height: 0.8 },
  brick: { label: 'Ladrillo', width: 0.25, height: 0.16 },
  tile: { label: 'Azulejo', width: 0.3, height: 0.3 },
  wood: { label: 'Madera', width: 1.2, height: 0.5 },
};

const SIZE = 128;
const TAU = 2 * Math.PI;
const surfaceLabels = { floor: 'Piso', ceiling: 'Techo', wall: 'Pared' };
const isVertex = (point) => Array.isArray(point) && point.length === 3 && point.every(Number.isFinite);

const finishShade = {
  plaster: (u, v, grain, cloud) => 240 + 27 * grain + 8 * cloud,
  concrete: (u, v, grain, cloud) => 218 + 32 * grain + 26 * cloud,
  brick: (u, v, grain, cloud) => {
    const row = Math.floor(v * 2);
    const joint = nearBorder((u + row * 0.5) % 1, 0.035) || nearBorder((v * 2) % 1, 0.055);
    return joint ? 238 : 178 + row * 15 + 20 * grain + 13 * cloud;
  },
  tile: (u, v, grain, cloud) => nearBorder(u, 0.025) || nearBorder(v, 0.025) ? 162 : 240 + 13 * cloud,
  wood: (u, v, grain, cloud) => nearBorder((v * 3) % 1, 0.02)
    ? 145 : 207 + 17 * Math.sin(TAU * (v * 27 + 0.3 * cloud)) + 16 * cloud + 11 * grain,
};

function nearBorder(value, thickness) {
  return Math.min(value, 1 - value) < thickness;
}

function materialTexture(finish, extent) {
  const pixels = new Uint8Array(SIZE * SIZE * 4);
  const shade = finishShade[finish];
  for (let y = 0; y < SIZE; y += 1) {
    for (let x = 0; x < SIZE; x += 1) {
      const u = x / SIZE;
      const v = y / SIZE;
      const grain = ((Math.imul(x + 137, 169087) ^ Math.imul(y + 73, 72011)) & 255) / 255 - 0.5;
      const cloud = Math.cos(TAU * (u + v)) * Math.sin(TAU * (3 * u - 2 * v));
      const index = (y * SIZE + x) * 4;
      const sample = Math.round(THREE.MathUtils.clamp(shade(u, v, grain, cloud), 0, 255));
      pixels[index] = pixels[index + 1] = pixels[index + 2] = sample;
      pixels[index + 3] = 255;
    }
  }
  const texture = new THREE.DataTexture(pixels, SIZE, SIZE);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.channel = 1;
  texture.repeat.set(extent / FINISHES[finish].width, extent / FINISHES[finish].height);
  texture.magFilter = THREE.LinearFilter;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

/**
 * ScanIt's structure GLB emits one consecutive vertex and index range per spatial surface.
 * Verify the vertex order before assigning materials, including legacy artifacts.
 */
export class SurfaceFinishes {
  static from(mesh, spatial) {
    if (!mesh?.isMesh || !mesh.geometry.index || Array.isArray(mesh.material) || !Array.isArray(spatial?.surfaces)) return null;
    const geometry = mesh.geometry;
    const position = geometry.getAttribute('position');
    if (!position || !spatial.surfaces.length) return null;
    const projected = new Float32Array(position.count * 2);
    const axes = roomAxes(spatial);
    const surfaces = [];
    let firstVertex = 0;
    let firstIndex = 0;
    let walls = 0;
    for (const surface of spatial.surfaces) {
      const { id, kind, vertices } = surface ?? {};
      if (!Object.hasOwn(surfaceLabels, kind) || typeof id !== 'string' || !Array.isArray(vertices)
        || vertices.length < 3 || !vertices.every(isVertex)) return null;
      const [origin, next] = vertices;
      const dx = next[0] - origin[0];
      const dz = next[2] - origin[2];
      const length = Math.hypot(dx, dz);
      if (kind === 'wall' && !length) return null;
      for (const [offset, [x, y, z]] of vertices.entries()) {
        const vertex = firstVertex + offset;
        if (position.getX(vertex) !== Math.fround(x) || position.getY(vertex) !== Math.fround(y) || position.getZ(vertex) !== Math.fround(z)) return null;
        const [ox, oy, oz] = origin;
        const uv = kind === 'wall' ? [((x - ox) * dx + (z - oz) * dz) / length, y - oy] : planCoordinates(x, z, axes);
        projected.set(uv, vertex * 2);
      }
      const count = (vertices.length - 2) * 3;
      const index = geometry.index;
      for (let entry = firstIndex; entry < firstIndex + count; entry += 1) {
        const vertex = index.getX(entry);
        if (!Number.isInteger(vertex) || vertex < firstVertex || vertex >= firstVertex + vertices.length) return null;
      }
      surfaces.push({ id, label: kind === 'wall' ? `Pared ${++walls}` : surfaceLabels[kind], firstIndex, count });
      firstVertex += vertices.length;
      firstIndex += count;
    }
    if (firstVertex !== position.count || firstIndex !== geometry.index.count) return null;
    const size = new THREE.Box3().setFromBufferAttribute(position).getSize(new THREE.Vector3());
    const width = Math.max(size.x, size.z);
    if (!(width > 0)) return null;
    const repeatScale = spatial.coordinate_system?.unit === 'm' ? 1 : 4 / width;
    return new SurfaceFinishes(mesh, surfaces, projected, repeatScale);
  }

  constructor(mesh, surfaces, projected, repeatScale) {
    this.mesh = mesh;
    this.surfaces = surfaces;
    this.repeatScale = repeatScale;
    this.base = mesh.material;
    this.originalGroups = [...mesh.geometry.groups];
    this.originalUv = mesh.geometry.getAttribute('uv1');
    this.materials = new Map();
    this.textures = new Map();
    mesh.geometry.setAttribute('uv1', new THREE.BufferAttribute(projected, 2));
  }

  setBase(material) {
    this.base = material;
    this.applyMaterials();
  }

  set(id, { texture = '', color = '' }) {
    if (!this.surfaces.some((surface) => surface.id === id)) return;
    const existing = this.materials.get(id);
    if (texture || color) {
      let map = null;
      if (Object.hasOwn(FINISHES, texture)) {
        if (!this.textures.has(texture)) this.textures.set(texture, materialTexture(texture, this.repeatScale));
        map = this.textures.get(texture);
      }
      if (existing) {
        existing.color.set(color || '#ffffff');
        if (existing.map !== map) {
          existing.map = map;
          existing.needsUpdate = true;
        }
        return;
      }
      this.materials.set(id, new THREE.MeshBasicMaterial({ color: color || '#ffffff', map, side: this.base.side }));
    } else if (existing) {
      existing.dispose();
      this.materials.delete(id);
    }
    this.applyMaterials();
  }

  applyMaterials() {
    const geometry = this.mesh.geometry;
    geometry.clearGroups();
    if (!this.materials.size) {
      geometry.groups = [...this.originalGroups];
      this.mesh.material = this.base;
      return;
    }
    const materials = [this.base];
    for (const { id, firstIndex, count } of this.surfaces) {
      const material = this.materials.get(id);
      if (material) materials.push(material);
      geometry.addGroup(firstIndex, count, material ? materials.length - 1 : 0);
    }
    this.mesh.material = materials;
  }

  dispose() {
    for (const material of this.materials.values()) material.dispose();
    for (const map of this.textures.values()) map.dispose();
    this.mesh.material = this.base;
    this.mesh.geometry.groups = this.originalGroups;
    if (this.originalUv) this.mesh.geometry.setAttribute('uv1', this.originalUv);
    else this.mesh.geometry.deleteAttribute('uv1');
  }
}
