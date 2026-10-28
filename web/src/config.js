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
 * construir (`VITE_SCANIT_API_BASE_URL`), la inyecta la app iOS en su `WKWebView`
 * (`window.__SCANIT_CONFIG__`) o, solo en desarrollo, se sobrescribe con `?api=`.
 * El escaneo se indica con `?scan=` o lo inyecta la app.
 *
 * La configuración inyectada tiene prioridad: solo el código nativo puede
 * escribirla (un enlace no puede), por eso se admite también en producción.
 *
 * Aquí nunca hay credenciales: el navegador solo recibe las URLs prefirmadas
 * que genera el backend.
 *
 * @param {{ search?: string, env?: Record<string, any>, injected?: { apiBaseUrl?: string, scanId?: string, embedded?: boolean } | null }} [input]
 * @returns {{ apiBaseUrl: string | null, scanId: string | null, embedded: boolean }}
 */
export function resolveConfig({ search = '', env = {}, injected = null } = {}) {
  const params = new URLSearchParams(search);
  const fromQuery = env.DEV ? params.get('api') : null;
  const raw = injected?.apiBaseUrl || fromQuery || env.VITE_SCANIT_API_BASE_URL || '';
  const scan = injected?.scanId || params.get('scan');
  return {
    apiBaseUrl: raw ? normalizeBaseUrl(raw) : null,
    scanId: scan ? validateScanId(scan) : null,
    embedded: injected?.embedded === true,
  };
}
