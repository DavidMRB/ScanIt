import { FINISHES } from './surfaceFinishes.js';

export const HEX_COLOR = /^#[0-9a-f]{6}$/i;

export function normalizeFinishes(value) {
  const finishes = {};
  if (!value || typeof value !== 'object') return finishes;
  for (const [id, entry] of Object.entries(value)) {
    if (!/^(wall|floor|ceiling)-[0-9]+$/.test(id)) continue;
    const texture = typeof entry?.texture === 'string' && Object.hasOwn(FINISHES, entry.texture) ? entry.texture : '';
    const color = typeof entry?.color === 'string' && HEX_COLOR.test(entry.color) ? entry.color : '';
    if (texture || color) finishes[id] = { texture, color };
  }
  return finishes;
}

export function browserFinishPreferences(win, apiBaseUrl) {
  const key = (scanId) => JSON.stringify(['scanit-finishes', apiBaseUrl, scanId]);
  return {
    load(scanId) {
      try { return normalizeFinishes(JSON.parse(win.localStorage.getItem(key(scanId)))); } catch { return {}; }
    },
    save(scanId, surfaces) {
      try { win.localStorage.setItem(key(scanId), JSON.stringify(normalizeFinishes(surfaces))); } catch { /* storage unavailable */ }
    },
  };
}
