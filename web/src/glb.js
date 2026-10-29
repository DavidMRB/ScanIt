import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { ViewerError } from './errors.js';

/**
 * Interpreta los bytes de un GLB (malla o nube de puntos, `docs/specs/07`). El
 * backend exporta en `scanit-right-handed-y-up`, la misma convención de glTF
 * (+Y arriba, mano derecha): no hace falta ninguna conversión de ejes.
 *
 * @param {Uint8Array} bytes
 * @returns {Promise<{ scene: import('three').Group, asset: Record<string, any> }>}
 */
export function parseGlb(bytes) {
  const buffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
  return new Promise((resolve, reject) => {
    const invalid = (cause) => reject(new ViewerError('INVALID_GLB', 'El archivo del modelo no es un GLB válido.', { cause }));
    try {
      new GLTFLoader().parse(buffer, '', (gltf) => resolve({ scene: gltf.scene, asset: gltf.asset ?? {} }), invalid);
    } catch (cause) {
      invalid(cause); // GLTFLoader lanza de forma síncrona ante algunos formatos corruptos
    }
  });
}
