import { ArtifactSession } from './artifactSession.js';
import { downloadArtifact } from './assetLoader.js';
import { CalibrationSheetPanel } from './calibrationSheet.js';
import { validateScanId } from './config.js';
import { ViewerError } from './errors.js';
import { parseGlb } from './glb.js';
import { describeResult } from './metadata.js';
import { fetchModels } from './modelsApi.js';
import { NavigationPanel } from './navigationUi.js';
import { FinishesPanel } from './finishesUi.js';
import { saveFinishDesign } from './finishDesignApi.js';
import { downloadModel, exportModel } from './exportModel.js';
import { EditAccess } from './editAccess.js';
import { FurniturePanel, saveFurniture } from './furniture.js';
import { ModelViewer } from './viewer.js';

const STATES = ['idle', 'loading', 'loaded', 'error'];

/**
 * Controlador del visor: consulta `GET /models`, descarga `model.glb` con la URL
 * prefirmada (renovándola si caduca) y lo muestra. Los textos de la interfaz
 * se escriben con `textContent`; nada del backend se interpreta como HTML.
 */
export class ViewerApp {
  /**
   * @param {object} options
   * @param {HTMLElement} options.root
   * @param {{ apiBaseUrl: string | null, scanId: string | null }} options.config
   * @param {typeof fetch} [options.fetchImpl]
   * @param {(stage: HTMLElement) => { setModel(o: any): void, frame(): void, dispose(): void, stats: any }} [options.createViewer]
   * @param {() => number} [options.now]
   * @param {(state: string, message: string) => void} [options.onState]  notificación de cambios de estado (puente nativo)
   */
  constructor({ root, config, onState = () => {}, fetchImpl = (...args) => globalThis.fetch(...args), createViewer = (stage) => new ModelViewer(stage), now = () => Date.now() }) {
    this.config = config;
    this.onState = onState;
    this.fetchImpl = fetchImpl;
    this.now = now;
    this.state = 'idle';
    /** @type {AbortController | null} */
    this._abort = null;
    /** @type {ArtifactSession | null} */
    this.session = null;
    this._build(root, config.embedded === true);
    this.viewer = createViewer(this.stage);
    this.editAccess = new EditAccess(root, config.apiBaseUrl, this.fetchImpl, config.embedded);
    this.furniture = new FurniturePanel(root, this.viewer, this.editAccess, {
      embedded: config.embedded,
      inspect: () => this.navigation?.setMode('inspect'),
      save: (revision, objects) => saveFurniture({
        apiBaseUrl: config.apiBaseUrl, scanId: this.session.models.scanId, jobId: this.session.models.jobId,
        revision, objects, fetchImpl: this.fetchImpl, signal: this._abort.signal, token: this.editAccess.credential(),
      }),
    });
    this.finishes = new FinishesPanel(root, {
      onSave: (scanId, surfaces) => config.onFinishSave?.(scanId, surfaces),
      onPublish: (scanId, revision, surfaces) => saveFinishDesign({
        apiBaseUrl: this.config.apiBaseUrl, scanId, jobId: this.session.models.jobId, revision, surfaces,
        fetchImpl: this.fetchImpl, signal: this._abort.signal,
        native: config.saveNativeFinish, credential: () => this.editAccess.credential(),
      }),
      onExport: (scanId) => this._exportModel(scanId),
    });
    // Navegación y mediciones (Task 015): solo si el visor las soporta (el ModelViewer real sí).
    this.navigation = typeof this.viewer.setMode === 'function' ? new NavigationPanel({
      root, stage: this.stage, viewer: this.viewer,
      registerReference: config.embedded ? null : async (measurementId, meters) => {
        const scanId = this.session.models.scanId;
        const signal = this._abort.signal;
        const token = this.editAccess.credential();
        const response = await this.fetchImpl(`${config.apiBaseUrl}/scans/${scanId}/measurements/reference`, {
          method: 'POST', signal, credentials: 'omit', cache: 'no-store',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({ measurement_id: measurementId, m_real: meters }),
        });
        const data = await response.json().catch(() => null);
        if (!response.ok || !Array.isArray(data?.measurements)) {
          throw new ViewerError(data?.error_code, data?.message ?? 'No se pudo guardar o confirmar la medida real.');
        }
        return data;
      },
    }) : null;
    // Hoja imprimible ArUco: solo en el navegador (en la app iOS se pide desde la pantalla nativa).
    const sheetSection = /** @type {HTMLElement} */ (root.querySelector('[data-role="aruco-sheet"]'));
    this.calibrationSheet = config.embedded !== true && config.apiBaseUrl
      ? new CalibrationSheetPanel({ section: sheetSection, apiBaseUrl: config.apiBaseUrl, fetchImpl: this.fetchImpl })
      : null;
  }

  _build(root, embedded) {
    root.classList.toggle('embedded', embedded);
    root.innerHTML = `
      <header class="topbar">
        <button type="button" class="mobile-menu-toggle" data-role="mobile-menu-toggle" aria-label="Abrir menú del visor"
          aria-haspopup="dialog" aria-controls="mobile-viewer-menu" aria-expanded="false" hidden>
          <span aria-hidden="true"></span>
        </button>
        <h1>ScanIt · Visor 3D</h1>
        <form data-role="scan-form" autocomplete="off">
          <label>Escaneo <input data-role="scan-input" name="scan" maxlength="64" spellcheck="false" placeholder="scan-xxxxxxxxxxxx"></label>
          <button type="submit">Cargar</button>
        </form>
        <button type="button" data-role="mobile-viewer-close" hidden>Cerrar visor</button>
        <div data-role="status" role="status" aria-live="polite"></div>
      </header>
      <main class="layout">
        <section class="stage-wrap">
          <div data-role="stage" class="stage" aria-label="Vista 3D del modelo"></div>
          <div class="toolbar">
            <div class="modes" role="group" aria-label="Modo de navegación">
              <button type="button" data-role="mode-inspect" aria-pressed="true">Inspección</button>
              <button type="button" data-role="mode-walk" aria-pressed="false">Recorrido</button>
              <button type="button" data-role="mode-measure" aria-pressed="false">Medir</button>
            </div>
            <div class="modes layers" role="group" aria-label="Capas del modelo" data-role="layers" hidden>
              <button type="button" data-role="layer-structure" aria-pressed="true">Estructura</button>
              <button type="button" data-role="layer-detail" aria-pressed="false">Detalle</button>
              <button type="button" data-role="layer-both" aria-pressed="false">Ambos</button>
            </div>
            <div class="modes" data-role="structure-photos" hidden>
              <button type="button" data-role="photos-toggle" aria-pressed="true">Fotos</button>
            </div>
            <details class="finishes" data-role="finishes" hidden>
              <summary>Acabados</summary>
              <div class="finish-editor">
                <label>Superficie <select data-role="finish-surface"></select></label>
                <label>Textura <select data-role="finish-texture"><option value="">Original</option></select></label>
                <label>Espectro <input class="finish-hue" data-role="finish-hue" type="range" min="0" max="359" value="0"></label>
                <label>Tonalidad <input class="finish-tone" data-role="finish-tone" type="range" min="0" max="100" value="55"></label>
                <label>Color <span class="finish-color">
                  <span data-role="finish-sample" aria-hidden="true"></span>
                  <input data-role="finish-color" placeholder="Original" maxlength="7" spellcheck="false" autocomplete="off">
                </span></label>
                <button type="button" data-role="finish-reset">Restaurar superficie</button>
                <div class="finish-actions">
                  <button type="button" data-role="finish-save">Guardar acabados</button>
                  <button type="button" data-role="finish-export">Exportar GLB</button>
                </div>
                <output class="finish-status" data-role="finish-status" role="status"></output>
              </div>
            </details>
            <details class="finishes" data-role="furniture" hidden>
              <summary>Muebles</summary>
              <div class="finish-editor furniture-editor">
                <button type="button" data-role="furniture-plan">Vista desde arriba</button>
                <label>Pieza <select data-role="furniture-items"></select></label>
                <label>Tipo <select data-role="furniture-type"></select></label>
                <div class="furniture-size">
                  <label>Ancho (cm)<input type="number" min="1" step="any" data-role="furniture-width"></label>
                  <label>Fondo (cm)<input type="number" min="1" step="any" data-role="furniture-depth"></label>
                  <label>Alto (cm)<input type="number" min="1" step="any" data-role="furniture-height"></label>
                </div>
                <label>Giro (°) <input type="number" min="0" max="359" data-role="furniture-rotation"></label>
                <div class="finish-actions">
                  <button type="button" data-role="furniture-place">Colocar en el piso</button>
                  <button type="button" data-role="furniture-remove">Quitar</button>
                  <button type="button" data-role="furniture-save">Guardar distribución</button>
                </div>
                <output class="finish-status" role="status" data-role="furniture-status"></output>
              </div>
            </details>
            <button type="button" data-role="frame">Reencuadrar</button>
            <button type="button" data-role="plan" hidden>Planta</button>
            <button type="button" data-role="reload">Recargar</button>
            <details class="finishes" data-role="edit-access" hidden>
              <summary>Autorizar edición</summary>
              <div class="finish-editor">
                <button type="button" data-role="edit-authorize">Mostrar código QR</button>
                <img data-role="edit-qr" width="195" height="195" alt="Código para autorizar la edición" hidden>
                <code data-role="edit-code" hidden></code>
                <output role="status" data-role="edit-status"></output>
              </div>
            </details>
            <form class="eye-height" data-role="eye-height-form" autocomplete="off" hidden>
              <label>Estatura de la persona (cm) <input data-role="eye-height" inputmode="decimal" aria-describedby="eye-height-status"></label>
              <button type="submit" data-role="eye-height-apply">Aplicar</button>
              <small id="eye-height-status" data-role="eye-height-status" role="status"></small>
            </form>
          </div>
          <div class="mode-message" data-role="mode-message" role="status"></div>
          <div class="joystick" data-role="joystick" hidden aria-label="Joystick para moverte por la habitación"><div class="knob"></div></div>
          <div class="measure-bar" data-role="measure-bar" hidden>
            <span data-role="measure-hint">Toca dos puntos del modelo para medir la distancia entre ellos.</span>
            <span data-role="measure-result"></span>
            <button type="button" data-role="measure-clear">Borrar</button>
          </div>
        </section>
        <aside class="info" aria-label="Información del modelo" data-role="sheet">
          <button type="button" class="sheet-toggle" data-role="sheet-toggle" aria-expanded="false" aria-controls="model-sheet-body">Información del modelo</button>
          <div class="sheet-body" id="model-sheet-body">
            <dl data-role="info"></dl>
            <ul data-role="notes"></ul>
            <section class="measurements" data-role="measurements" hidden>
              <h2>Mediciones</h2>
              <label class="check"><input type="checkbox" data-role="measurements-visible" checked> Mostrar en el modelo</label>
              <ul data-role="measurement-list"></ul>
            </section>
            <section class="aruco-sheet" data-role="aruco-sheet" hidden>
              <h2>Hoja de marcadores ArUco</h2>
              <p class="hint">Marcadores 0 y 1 (DICT_4X4_50) para la referencia métrica. Un marcador por página, a tamaño real.</p>
              <form data-role="aruco-form" autocomplete="off">
                <label>Lado (cm) <input data-role="aruco-side" name="side" inputmode="decimal" value="10"></label>
                <label>Papel <select data-role="aruco-paper" name="paper"><option value="letter" selected>Carta</option><option value="a4">A4</option></select></label>
                <button type="submit" data-role="aruco-generate">Generar PDF</button>
              </form>
              <div data-role="aruco-status" class="aruco-status" role="status" aria-live="polite"></div>
              <a data-role="aruco-link" hidden>Descargar hoja (PDF)</a>
            </section>
          </div>
        </aside>
      </main>
      ${embedded ? `<dialog id="mobile-viewer-menu" class="mobile-viewer-menu" aria-labelledby="mobile-menu-title">
        <div class="mobile-menu-header">
          <h2 id="mobile-menu-title">Opciones del visor</h2>
          <button type="button" data-role="mobile-menu-close" autofocus>Cerrar menú</button>
        </div>
        <button type="button" data-role="mobile-menu-info">Información del modelo</button>
        <button type="button" data-role="mobile-menu-authorize" hidden>Autorizar web</button>
      </dialog>` : ''}`;
    const q = (role) => /** @type {HTMLElement} */ (root.querySelector(`[data-role="${role}"]`));
    this.statusEl = q('status');
    this.stage = q('stage');
    this.infoEl = q('info');
    this.notesEl = q('notes');
    this.input = /** @type {HTMLInputElement} */ (q('scan-input'));
    this.reloadButton = q('reload');
    this.layersEl = q('layers');
    this.photosEl = q('structure-photos');
    this.photosToggle = q('photos-toggle');
    this.photosToggle.addEventListener('click', () => {
      const enabled = this.photosToggle.getAttribute('aria-pressed') !== 'true';
      this.viewer.setStructurePhotos(enabled);
      this.photosToggle.setAttribute('aria-pressed', String(enabled));
    });
    this.layerButtons = { structure: q('layer-structure'), detail: q('layer-detail'), both: q('layer-both') };
    for (const [view, button] of Object.entries(this.layerButtons)) button.addEventListener('click', () => this._setLayerView(view));
    q('scan-form').addEventListener('submit', (event) => {
      event.preventDefault();
      this.load(this.input.value.trim());
    });
    q('frame').addEventListener('click', () => this.viewer.frame());
    this.planButton = q('plan');
    this.planButton.addEventListener('click', () => {
      this.navigation?.setMode('inspect');
      this.viewer.plan?.();
    });
    const sheet = q('sheet');
    const toggle = q('sheet-toggle');
    // En pantallas pequeñas el panel es una hoja plegable; `aria-expanded` refleja su estado.
    const setSheetOpen = (open) => {
      sheet.dataset.open = String(open);
      toggle.setAttribute('aria-expanded', String(open));
      if (embedded) this.navigation?.setMovementControlsBlocked(open);
    };
    toggle.addEventListener('click', () => setSheetOpen(sheet.dataset.open !== 'true'));
    if (embedded) {
      const menu = root.querySelector('.mobile-viewer-menu');
      const menuToggle = q('mobile-menu-toggle');
      menu.append(root.querySelector('.toolbar'));
      menuToggle.hidden = false;
      menuToggle.addEventListener('click', () => {
        setSheetOpen(false);
        menu.showModal();
        menuToggle.setAttribute('aria-expanded', 'true');
        this.navigation?.setMovementControlsBlocked(true);
      });
      menu.addEventListener('close', () => {
        menuToggle.setAttribute('aria-expanded', 'false');
        this.navigation?.setMovementControlsBlocked(sheet.dataset.open === 'true');
      });
      q('mobile-menu-close').addEventListener('click', () => menu.close());
      q('mobile-menu-info').addEventListener('click', () => {
        setSheetOpen(true);
        menu.close();
        toggle.focus();
      });
      const closeViewer = q('mobile-viewer-close');
      closeViewer.hidden = !this.config.closeNativeViewer;
      closeViewer.addEventListener('click', () => this.config.closeNativeViewer?.());
      this.mobileAuthorize = q('mobile-menu-authorize');
      this.mobileAuthorize.addEventListener('click', () => {
        menu.close();
        this.config.authorizeNativeViewer?.();
      });
      for (const role of ['mode-inspect', 'mode-walk', 'mode-measure', 'plan', 'frame', 'reload']) {
        q(role).addEventListener('click', () => { if (menu.open) menu.close(); });
      }
    }
    this.reloadButton.addEventListener('click', () => this.load(this.input.value.trim()));
    this._setState('idle', 'Indica el identificador de un escaneo publicado.');
  }

  /** @param {'idle'|'loading'|'loaded'|'error'} state @param {string} text */
  _setState(state, text) {
    if (!STATES.includes(state)) throw new Error(`Estado desconocido: ${state}`);
    this.state = state;
    if (this.mobileAuthorize) this.mobileAuthorize.hidden = state !== 'loaded' || !this.config.authorizeNativeViewer;
    this.statusEl.dataset.state = state;
    this.statusEl.textContent = text;
    this.statusEl.setAttribute('role', state === 'error' ? 'alert' : 'status');
    this.onState(state, text);
  }

  /** Muestra un error de configuración u otro fallo previo a la carga. @param {string} message */
  showError(message) {
    this._setState('error', message);
  }

  _row(label, value) {
    const dt = document.createElement('dt');
    dt.textContent = label;
    const dd = document.createElement('dd');
    dd.textContent = value;
    this.infoEl.append(dt, dd);
    return dd;
  }

  /** El interruptor solo aparece si el modelo trae las dos capas (estructura y detalle). */
  _setupLayers() {
    const available = typeof this.viewer.hasLayers === 'function' && this.viewer.hasLayers();
    this.layersEl.hidden = !available;
    this.photosToggle.setAttribute('aria-pressed', 'true');
    if (available) this._setLayerView(this.viewer.layerView);
    else this._updatePhotosVisibility(this.viewer.layerView);
  }

  _updatePhotosVisibility(view) {
    this.photosEl.hidden = view === 'detail' || !this.viewer.hasStructurePhotos?.();
    this.finishes.setLayer(view);
    this.furniture.setLayer(view);
  }

  /** @param {'structure' | 'detail' | 'both'} view */
  _setLayerView(view) {
    this.viewer.setLayerView(view);
    this._updatePhotosVisibility(view);
    for (const [name, button] of Object.entries(this.layerButtons)) button.setAttribute('aria-pressed', String(name === view));
    if (this._contentValue) this._contentValue.textContent = describeStats(this.viewer.stats);
  }

  _resetInfo() {
    this.infoEl.replaceChildren();
    this.notesEl.replaceChildren();
    delete this.infoEl.dataset.metric;
  }

  /**
   * Carga un escaneo. Cancela cualquier carga anterior.
   * @param {string} scanId
   */
  async load(scanId) {
    this._abort?.abort();
    const abort = new AbortController();
    this._abort = abort;
    this.planButton.hidden = true;
    this.editAccess.load(null, null);
    this.furniture.load(null, null);
    this._resetInfo();
    this._contentValue = null;
    this.layersEl.hidden = true;
    this.photosEl.hidden = true;
    this.finishes.load(null, null, {});
    this.finishes.setLayer(null);
    this.navigation?.reset();
    try {
      validateScanId(scanId);
      if (!this.config.apiBaseUrl) {
        throw new ViewerError('MISSING_API_BASE_URL', 'Falta la URL del backend (VITE_SCANIT_API_BASE_URL).');
      }
      this.input.value = scanId;
      this._setState('loading', 'Consultando el backend…');
      const { apiBaseUrl } = this.config;
      this.session = new ArtifactSession({
        fetchModels: () => fetchModels({ apiBaseUrl, scanId, fetchImpl: this.fetchImpl, signal: abort.signal }),
        now: this.now,
      });
      await this.session.refresh();
      if (abort.signal.aborted) return;

      const options = { fetchImpl: this.fetchImpl, signal: abort.signal };
      this._setState('loading', 'Descargando el modelo… 0 %');
      const { bytes, artifact } = await downloadArtifact(this.session, 'model.glb', {
        ...options,
        onProgress: (fraction) => {
          if (!abort.signal.aborted) {
            this._setState('loading', fraction === null ? 'Descargando el modelo…' : `Descargando el modelo… ${Math.round(fraction * 100)} %`);
          }
        },
      });
      this._setState('loading', 'Preparando el modelo…');
      const { scene } = await parseGlb(bytes);
      if (abort.signal.aborted) return;
      this.viewer.setModel(scene);
      this.navigation?.setModel();

      this._row('Escaneo', scanId);
      this._showCreatedAt(this.session.models?.createdAt);
      this._row('Modelo', `${artifact.name} (${formatBytes(bytes.length)})`);
      this._contentValue = this._row('Contenido', describeStats(this.viewer.stats));
      this._setupLayers();
      this._setState('loaded', 'Modelo cargado.');
      await this._loadMetadata(options, scanId);
    } catch (error) {
      if (abort.signal.aborted) return;
      this._setState('error', error instanceof ViewerError ? error.message : `Error inesperado: ${error?.message ?? error}`);
    }
  }

  /** `result.json` es informativo: si falla, el modelo sigue visible. */
  async _loadMetadata(options, scanId) {
    try {
      const { bytes } = await downloadArtifact(this.session, 'result.json', options);
      if (options.signal?.aborted) return;
      const result = JSON.parse(new TextDecoder().decode(bytes));
      if (!Number.isFinite(Date.parse(this.session.models?.createdAt))) this._showCreatedAt(result?.created_at);
      const { metricStatus, rows, notes } = describeResult(result);
      this.infoEl.dataset.metric = metricStatus;
      this.navigation?.setResult(result);
      this.planButton.hidden = !this.viewer.setPlanGeometry?.(result?.spatial_result);
      const finishes = this.viewer.configureSurfaceFinishes?.(result?.spatial_result);
      this.furniture.load(result?.spatial_result, this.session.models?.furnitureDesign);
      const canRegisterReference = !this.config.embedded && this.navigation?.measurements.length > 0;
      if ((finishes && this.session.models?.finishDesign) || this.furniture.available || canRegisterReference) {
        this.editAccess.load(scanId, options.signal);
      }
      this.finishes.load(finishes, scanId, this.config.loadFinishes?.(scanId), this.session.models?.finishDesign);
      this.finishes.setLayer(this.viewer.layerView);
      for (const [label, value] of rows) this._row(label, value);
      for (const note of notes) {
        const li = document.createElement('li');
        li.textContent = note;
        this.notesEl.append(li);
      }
    } catch (error) {
      if (options.signal?.aborted) return;
      const li = document.createElement('li');
      li.textContent = `No se pudieron cargar los metadatos del resultado${error instanceof ViewerError ? ` (${error.code})` : ''}.`;
      this.notesEl.append(li);
    }
  }

  _showCreatedAt(timestamp) {
    const milliseconds = Date.parse(timestamp);
    if (Number.isFinite(milliseconds)) {
      const format = new Intl.DateTimeFormat('es', { dateStyle: 'medium', timeStyle: 'short' });
      this._row('Fecha de creación', format.format(milliseconds));
    }
  }

  async _exportModel(scanId) {
    const signal = this._abort.signal;
    try {
      const blob = await exportModel(this.viewer.model);
      if (!signal.aborted) downloadModel(blob, `${scanId}-acabados.glb`);
    } catch (cause) {
      throw new ViewerError('GLB_EXPORT_FAILED', 'No se pudo exportar el modelo con sus acabados.', { cause });
    }
  }

  dispose() {
    this._abort?.abort();
    this.navigation?.dispose();
    this.calibrationSheet?.dispose();
    this.furniture.dispose();
    this.viewer.dispose();
  }
}

function formatBytes(bytes) {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function describeStats(stats) {
  if (stats.primitive === 'points') return `nube de puntos (${stats.points.toLocaleString('es-ES')} puntos)`;
  if (stats.primitive === 'mesh') return `malla (${Math.round(stats.triangles).toLocaleString('es-ES')} triángulos)`;
  if (stats.primitive === 'mixed') return 'malla y puntos';
  return 'vacío';
}
