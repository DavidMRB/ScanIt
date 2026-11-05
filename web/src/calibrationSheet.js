import { ViewerError } from './errors.js';

/** Papeles que admite `GET /calibration-board/sheet.pdf`. */
export const SHEET_PAPERS = { letter: 'Carta', a4: 'A4' };

/**
 * URL de la hoja imprimible de la ScanIt Calibration Board. El lado se escribe en
 * centímetros (como en la app) y se envía en metros (`marker_side_m`), la unidad de la API.
 * Los rangos los valida el backend.
 * @param {string} apiBaseUrl
 * @param {{ markerSideCm: string | number, paper: string }} options
 */
export function buildSheetUrl(apiBaseUrl, { markerSideCm, paper }) {
  const side = Number(String(markerSideCm).trim().replace(',', '.'));
  if (!Number.isFinite(side) || side <= 0) {
    throw new ViewerError('INVALID_MARKER_SIDE', 'Indica el lado del marcador en centímetros (un número mayor que 0).');
  }
  if (!Object.hasOwn(SHEET_PAPERS, paper)) {
    throw new ViewerError('INVALID_PAPER', 'Papel no admitido.');
  }
  const url = new URL(`${apiBaseUrl}/calibration-board/sheet.pdf`);
  url.searchParams.set('marker_side_m', String(Number((side / 100).toFixed(4))));
  url.searchParams.set('paper', paper);
  return url.href;
}

/** Nombre del archivo según `Content-Disposition`, o uno por defecto. @param {string | null} header */
export function sheetFilename(header) {
  const match = /filename="([^"]+)"/.exec(header ?? '');
  return match ? match[1] : 'scanit-aruco.pdf';
}

/**
 * Panel para pedir la hoja al backend y descargarla. Solo en el navegador: dentro de la app
 * iOS la hoja se pide desde la pantalla nativa de referencia métrica. Los mensajes se
 * escriben con `textContent`.
 */
export class CalibrationSheetPanel {
  /**
   * @param {object} options
   * @param {HTMLElement} options.section
   * @param {string} options.apiBaseUrl
   * @param {typeof fetch} options.fetchImpl
   * @param {(blob: Blob) => string} [options.createObjectURL]
   * @param {(url: string) => void} [options.revokeObjectURL]
   */
  constructor({ section, apiBaseUrl, fetchImpl, createObjectURL = (b) => URL.createObjectURL(b), revokeObjectURL = (u) => URL.revokeObjectURL(u) }) {
    this.apiBaseUrl = apiBaseUrl;
    this.fetchImpl = fetchImpl;
    this.createObjectURL = createObjectURL;
    this.revokeObjectURL = revokeObjectURL;
    /** @type {string | null} */
    this.objectUrl = null;
    const q = (role) => /** @type {HTMLElement} */ (section.querySelector(`[data-role="${role}"]`));
    this.side = /** @type {HTMLInputElement} */ (q('aruco-side'));
    this.paper = /** @type {HTMLSelectElement} */ (q('aruco-paper'));
    this.status = q('aruco-status');
    this.link = /** @type {HTMLAnchorElement} */ (q('aruco-link'));
    this.button = /** @type {HTMLButtonElement} */ (q('aruco-generate'));
    q('aruco-form').addEventListener('submit', (event) => {
      event.preventDefault();
      this.generate();
    });
    section.hidden = false;
  }

  async generate() {
    this._clearLink();
    this.button.disabled = true;
    this.status.dataset.state = 'loading';
    this.status.textContent = 'Generando la hoja…';
    try {
      const url = buildSheetUrl(this.apiBaseUrl, { markerSideCm: this.side.value, paper: this.paper.value });
      let response;
      try {
        response = await this.fetchImpl(url, { cache: 'no-store' });
      } catch {
        throw new ViewerError('NETWORK_ERROR', 'No se pudo contactar con el backend para generar la hoja.');
      }
      if (!response.ok) throw await sheetError(response);
      const blob = await response.blob();
      this.objectUrl = this.createObjectURL(blob);
      this.link.href = this.objectUrl;
      this.link.download = sheetFilename(response.headers.get('content-disposition'));
      this.link.hidden = false;
      this.status.dataset.state = 'loaded';
      this.status.textContent = 'Hoja lista: descárgala e imprímela al 100 % («Tamaño real»).';
    } catch (error) {
      this.status.dataset.state = 'error';
      this.status.textContent = error instanceof ViewerError ? error.message : `Error inesperado: ${error?.message ?? error}`;
    } finally {
      this.button.disabled = false;
    }
  }

  _clearLink() {
    if (this.objectUrl) this.revokeObjectURL(this.objectUrl);
    this.objectUrl = null;
    this.link.hidden = true;
    this.link.removeAttribute('href');
  }

  dispose() {
    this._clearLink();
  }
}

/** Error explícito del backend (`error_code`, `message`, `details`). @param {Response} response */
async function sheetError(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    // Sin cuerpo JSON: se informa el estado HTTP.
  }
  if (!body?.message) return new ViewerError('SHEET_FAILED', `El backend respondió ${response.status} al generar la hoja.`);
  const max = body.details?.max_marker_side_m;
  const extra = typeof max === 'number' ? ` Máximo para este papel: ${(max * 100).toFixed(1).replace('.', ',')} cm.` : '';
  return new ViewerError(body.error_code ?? 'SHEET_FAILED', `${body.message}${extra}`);
}
