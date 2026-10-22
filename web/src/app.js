import { ArtifactSession } from './artifactSession.js';
import { downloadArtifact } from './assetLoader.js';
import { validateScanId } from './config.js';
import { ViewerError } from './errors.js';
import { parseGlb } from './glb.js';
import { describeResult } from './metadata.js';
import { fetchModels } from './modelsApi.js';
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
  }

  _build(root, embedded) {
    root.classList.toggle('embedded', embedded);
    root.innerHTML = `
      <header class="topbar">
        <h1>ScanIt · Visor 3D</h1>
        <form data-role="scan-form" autocomplete="off">
          <label>Escaneo <input data-role="scan-input" name="scan" maxlength="64" spellcheck="false" placeholder="scan-xxxxxxxxxxxx"></label>
          <button type="submit">Cargar</button>
        </form>
        <div data-role="status" role="status" aria-live="polite"></div>
      </header>
      <main class="layout">
        <section class="stage-wrap">
          <div data-role="stage" class="stage" aria-label="Vista 3D del modelo"></div>
          <div class="toolbar">
            <button type="button" data-role="frame">Reencuadrar</button>
            <button type="button" data-role="reload">Recargar</button>
          </div>
        </section>
        <aside class="info" aria-label="Información del modelo" data-role="sheet">
          <button type="button" class="sheet-toggle" data-role="sheet-toggle" aria-expanded="false">Información del modelo</button>
          <div class="sheet-body">
            <dl data-role="info"></dl>
            <ul data-role="notes"></ul>
          </div>
        </aside>
      </main>`;
    const q = (role) => /** @type {HTMLElement} */ (root.querySelector(`[data-role="${role}"]`));
    this.statusEl = q('status');
    this.stage = q('stage');
    this.infoEl = q('info');
    this.notesEl = q('notes');
    this.input = /** @type {HTMLInputElement} */ (q('scan-input'));
    this.reloadButton = q('reload');
    q('scan-form').addEventListener('submit', (event) => {
      event.preventDefault();
      this.load(this.input.value.trim());
    });
    q('frame').addEventListener('click', () => this.viewer.frame());
    const sheet = q('sheet');
    const toggle = q('sheet-toggle');
    // En pantallas pequeñas el panel es una hoja plegable; `aria-expanded` refleja su estado.
    toggle.addEventListener('click', () => {
      const open = sheet.dataset.open !== 'true';
      sheet.dataset.open = String(open);
      toggle.setAttribute('aria-expanded', String(open));
    });
    this.reloadButton.addEventListener('click', () => this.load(this.input.value.trim()));
    this._setState('idle', 'Indica el identificador de un escaneo publicado.');
  }

  /** @param {'idle'|'loading'|'loaded'|'error'} state @param {string} text */
  _setState(state, text) {
    if (!STATES.includes(state)) throw new Error(`Estado desconocido: ${state}`);
    this.state = state;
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
    this._resetInfo();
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

      this._row('Escaneo', scanId);
      this._row('Modelo', `${artifact.name} (${formatBytes(bytes.length)})`);
      this._row('Contenido', describeStats(this.viewer.stats));
      this._setState('loaded', 'Modelo cargado.');
      await this._loadMetadata(options);
    } catch (error) {
      if (abort.signal.aborted) return;
      this._setState('error', error instanceof ViewerError ? error.message : `Error inesperado: ${error?.message ?? error}`);
    }
  }

  /** `result.json` es informativo: si falla, el modelo sigue visible. */
  async _loadMetadata(options) {
    try {
      const { bytes } = await downloadArtifact(this.session, 'result.json', options);
      const { metricStatus, rows, notes } = describeResult(JSON.parse(new TextDecoder().decode(bytes)));
      this.infoEl.dataset.metric = metricStatus;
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

  dispose() {
    this._abort?.abort();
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
