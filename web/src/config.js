import { ViewerError } from './errors.js';

/** Mismo patrón que `Identifier` del backend (`schemas.py`). */
export const SCAN_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

/**
 * Normaliza la URL base del backend. Solo `http(s)`, sin credenciales ni
 * parámetros, y sin barra final.
 * @param {string} value
 * @returns {string}
 */
export function normalizeBaseUrl(value) {
  let url;
  try {
    url = new URL(String(value).trim());
  } catch {
    throw new ViewerError('INVALID_API_BASE_URL', 'La URL base del backend no es válida.');
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new ViewerError('INVALID_API_BASE_URL', 'La URL base del backend debe ser http(s).');
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new ViewerError('INVALID_API_BASE_URL', 'La URL base no debe llevar credenciales ni parámetros.');
  }
  return url.href.replace(/\/+$/, '');
}

/** @param {string | null | undefined} value */
export function validateScanId(value) {
  if (!value || !SCAN_ID_PATTERN.test(value)) {
    throw new ViewerError('INVALID_SCAN_ID', 'El identificador del escaneo no es válido.');
  }
  return value;
}

/**
 * Configuración del visor. La URL del backend NO es un secreto: se fija al
 * construir (`VITE_SCANIT_API_BASE_URL`) y, solo en desarrollo, se puede
 * sobrescribir con `?api=`. El escaneo se indica con `?scan=`.
 *
 * Aquí nunca hay credenciales: el navegador solo recibe las URLs prefirmadas
 * que genera el backend.
 *
 * @param {{ search?: string, env?: Record<string, any> }} [input]
 * @returns {{ apiBaseUrl: string | null, scanId: string | null }}
 */
export function resolveConfig({ search = '', env = {} } = {}) {
  const params = new URLSearchParams(search);
  const fromQuery = env.DEV ? params.get('api') : null;
  const raw = fromQuery || env.VITE_SCANIT_API_BASE_URL || '';
  const scan = params.get('scan');
  return {
    apiBaseUrl: raw ? normalizeBaseUrl(raw) : null,
    scanId: scan ? validateScanId(scan) : null,
  };
}
