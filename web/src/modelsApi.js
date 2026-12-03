import { ViewerError } from './errors.js';
import { validateScanId } from './config.js';
import { parseFinishDesign } from './finishDesignApi.js';

/**
 * Cliente del contrato `GET /scans/{scan_id}/models`
 * (`docs/contracts/storage-and-result.md`).
 *
 * Cada artefacto lleva `storage_key` y, solo si el escaneo está `PUBLISHED`,
 * `url` (prefirmada, generada en esa petición) y `url_expires_at`. Las URLs
 * caducan: este módulo no las guarda; quien las use debe volver a pedirlas.
 */

/** Mensajes para los `error_code` del backend. */
const BACKEND_MESSAGES = {
  SCAN_NOT_FOUND: 'No existe ese escaneo en el backend.',
  MODEL_NOT_READY: 'El escaneo todavía no tiene un modelo procesado.',
  STORAGE_NOT_CONFIGURED: 'El escaneo está publicado, pero el backend no tiene el almacenamiento configurado para firmar URLs.',
};

/**
 * @typedef {object} Artifact
 * @property {string} name
 * @property {string} kind
 * @property {string} contentType
 * @property {string} storageKey
 * @property {number | null} sizeBytes
 * @property {string | null} sha256
 * @property {string} url          URL prefirmada (efímera)
 * @property {number} expiresAt    caducidad en ms desde la época
 *
 * @typedef {object} ModelsResponse
 * @property {string} scanId
 * @property {string} jobId
 * @property {string | null} createdAt
 * @property {{ revision: number, surfaces: object } | null} finishDesign
 * @property {string} publicationStatus
 * @property {Map<string, Artifact>} artifacts
 */

/**
 * @param {unknown} body
 * @returns {ModelsResponse}
 */
export function parseModelsResponse(body) {
  const data = /** @type {any} */ (body);
  if (!data || typeof data !== 'object' || typeof data.scan_id !== 'string' || !Array.isArray(data.artifacts)) {
    throw new ViewerError('INVALID_MODELS_RESPONSE', 'La respuesta del backend no cumple el contrato de /models.');
  }
  if (data.publication_status !== 'PUBLISHED') {
    const detail = data.publication_error?.message ? ` ${data.publication_error.message}` : '';
    const status = String(data.publication_status);
    throw new ViewerError(
      status === 'FAILED' ? 'PUBLICATION_FAILED' : 'NOT_PUBLISHED',
      status === 'FAILED'
        ? `La publicación del modelo falló.${detail}`
        : 'El modelo existe en el backend, pero todavía no está publicado en el almacenamiento.',
    );
  }
  /** @type {Map<string, Artifact>} */
  const artifacts = new Map();
  for (const raw of data.artifacts) {
    if (!raw || typeof raw.name !== 'string' || typeof raw.storage_key !== 'string') {
      throw new ViewerError('INVALID_MODELS_RESPONSE', 'Un artefacto no trae name y storage_key.');
    }
    if (typeof raw.url !== 'string' || !/^https?:\/\//.test(raw.url)) {
      throw new ViewerError('INVALID_MODELS_RESPONSE', `El artefacto ${raw.name} no trae una URL prefirmada.`);
    }
    const expiresAt = Date.parse(raw.url_expires_at);
    if (Number.isNaN(expiresAt)) {
      throw new ViewerError('INVALID_MODELS_RESPONSE', `El artefacto ${raw.name} no trae una caducidad válida.`);
    }
    artifacts.set(raw.name, {
      name: raw.name,
      kind: String(raw.kind ?? ''),
      contentType: String(raw.content_type ?? ''),
      storageKey: raw.storage_key,
      sizeBytes: Number.isFinite(raw.size_bytes) ? raw.size_bytes : null,
      sha256: typeof raw.sha256 === 'string' ? raw.sha256 : null,
      url: raw.url,
      expiresAt,
    });
  }
  if (!artifacts.has('model.glb')) {
    throw new ViewerError('INVALID_MODELS_RESPONSE', 'La respuesta no incluye model.glb.');
  }
  return {
    scanId: data.scan_id, jobId: String(data.job_id ?? ''), publicationStatus: data.publication_status,
    createdAt: typeof data.created_at === 'string' ? data.created_at : null, artifacts,
    finishDesign: parseFinishDesign(data.finish_design),
    furnitureDesign: Number.isSafeInteger(data.furniture_design?.revision) && Array.isArray(data.furniture_design.objects)
      ? data.furniture_design : null,
  };
}

/**
 * Pide al backend los artefactos con URLs prefirmadas frescas.
 * @param {{ apiBaseUrl: string, scanId: string, fetchImpl?: typeof fetch, signal?: AbortSignal }} options
 * @returns {Promise<ModelsResponse>}
 */
export async function fetchModels({ apiBaseUrl, scanId, fetchImpl = globalThis.fetch, signal }) {
  validateScanId(scanId);
  const url = `${apiBaseUrl}/scans/${encodeURIComponent(scanId)}/models`;
  let response;
  try {
    // Sin cookies ni caché: cada llamada debe generar URLs nuevas.
    response = await fetchImpl(url, { headers: { Accept: 'application/json' }, credentials: 'omit', cache: 'no-store', signal });
  } catch (cause) {
    if (signal?.aborted) throw cause;
    throw new ViewerError('BACKEND_UNREACHABLE', 'No se pudo contactar con el backend (red o CORS). Comprueba la URL del backend y SCANIT_VIEWER_ORIGINS.', { cause });
  }
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const code = typeof body?.error_code === 'string' ? body.error_code : `HTTP_${response.status}`;
    throw new ViewerError(code, BACKEND_MESSAGES[code] ?? body?.message ?? `El backend respondió ${response.status}.`, { status: response.status });
  }
  return parseModelsResponse(body);
}
