import { describeMeasurement, normalizeMeasurements, STATUS_LABELS } from './measurements.js';
import { PointMeasureTool } from './measureTool.js';
import { MeasurementOverlay } from './overlay.js';
import { ViewerError } from './errors.js';

const USER_MEASUREMENT_ID = 'user-measurement';
const CENTIMETERS_PER_METER = 100;
const EYE_BELOW_STATURE_CM = 15;
const heightFormat = new Intl.NumberFormat('es', { useGrouping: false, maximumFractionDigits: 8 });

/**
 * Interfaz de navegación y medición (Task 015) sobre el visor existente: modos
 * Inspección / Recorrido / Medir, joystick táctil, mediciones del resultado sobre el modelo y
 * lista con su estado métrico y su error. No descarga nada: usa el `result.json` que el visor ya
 * obtuvo con la URL prefirmada (Task 013), y no tiene credenciales.
 */
export class NavigationPanel {
  /**
   * @param {{ root: HTMLElement, stage: HTMLElement, viewer: any, registerReference?: ((id: string, meters: number) => Promise<any>) | null }} options
   */
  constructor({ root, stage, viewer, registerReference = null }) {
    this.root = root;
    this.stage = stage;
    this.viewer = viewer;
    this.registerReference = registerReference;
    this.mode = 'inspect';
    this.measurements = [];
    this.result = null;
    this.overlay = null;
    this.tool = null;
    this._offFrame = null;
    const q = (role) => /** @type {HTMLElement} */ (root.querySelector(`[data-role="${role}"]`));
    this.buttons = { inspect: q('mode-inspect'), walk: q('mode-walk'), measure: q('mode-measure') };
    this.joystick = q('joystick');
    this.movementControlsBlocked = false;
    this.knob = this.joystick.querySelector('.knob');
    this.measureBar = q('measure-bar');
    this.measureResult = q('measure-result');
    this.measureHint = q('measure-hint');
    this.listEl = q('measurement-list');
    this.sectionEl = q('measurements');
    this.visibleToggle = /** @type {HTMLInputElement} */ (q('measurements-visible'));
    this.message = q('mode-message');
    this.eyeHeightForm = q('eye-height-form');
    this.eyeHeightInput = q('eye-height');
    this.eyeHeightApply = q('eye-height-apply');
    this.eyeHeightStatus = q('eye-height-status');

    for (const [mode, button] of Object.entries(this.buttons)) button.addEventListener('click', () => this.setMode(mode));
    q('measure-clear').addEventListener('click', () => this.tool?.reset());
    this.visibleToggle.addEventListener('change', () => this.overlay?.setVisible(this.visibleToggle.checked));
    this.eyeHeightForm.addEventListener('submit', (event) => {
      event.preventDefault();
      this._applyEyeHeight();
    });
    this._bindJoystick();
    this.reset();
  }

  /** Sin modelo: nada que recorrer ni medir. */
  reset() {
    this._offFrame?.();
    this._offFrame = null;
    this.tool?.disable();
    this.tool = null;
    this.overlay?.dispose();
    this.overlay = null;
    this.measurements = [];
    this.result = null;
    this.listEl.replaceChildren();
    this.sectionEl.hidden = true;
    this.message.textContent = '';
    this._applyMode('inspect');
    for (const button of Object.values(this.buttons)) button.disabled = true;
  }

  /** Se llama al cargar el modelo: activa los modos con los límites por defecto (caja del modelo). */
  setModel() {
    this.reset();
    const viewer = this.viewer;
    this.overlay = new MeasurementOverlay({ scene: viewer.scene, camera: viewer.camera, container: this.stage, radius: () => viewer.radius() });
    this._offFrame = viewer.onFrame(() => this.overlay?.update(this.stage.clientWidth || 1, this.stage.clientHeight || 1));
    this._createTool({ unit: 'arbitrary_unit', metricStatus: 'unscaled' }, []);
    this.buttons.inspect.disabled = false;
    this.buttons.walk.disabled = false;
    this.buttons.measure.disabled = false;
  }

  _createTool(scale, snapPoints) {
    this.tool?.disable();
    this.tool = new PointMeasureTool({
      getModel: () => this.viewer.model,
      camera: this.viewer.camera,
      element: this.viewer.renderer.domElement,
      snapPoints,
      scale,
      onChange: (state) => this._onUserMeasurement(state),
    });
    if (this.mode === 'measure') this.tool.enable();
  }

  /**
   * Con el `result.json`: límites reales del recorrido, mediciones sobre el modelo y su lista.
   * @param {any} result
   */
  setResult(result) {
    if (!this.overlay) return;
    this.result = result;
    const spatial = result?.spatial_result;
    const unit = spatial?.coordinate_system?.unit === 'm' ? 'm' : 'arbitrary_unit';
    const metricStatus = ['validated', 'approximate'].includes(result?.metric_status) && unit === 'm' ? result.metric_status : 'unscaled';

    const floor = spatial?.surfaces?.find((s) => s.kind === 'floor');
    const ceiling = spatial?.surfaces?.find((s) => s.kind === 'ceiling');
    const bounds = spatial?.bounds;
    if (bounds?.min?.length === 3 && bounds?.max?.length === 3 && [...bounds.min, ...bounds.max].every(Number.isFinite)) {
      this.viewer.setNavigation({
        bounds,
        floorPolygon: floor?.vertices ?? null,
        ceilingY: ceiling?.vertices?.[0]?.[1],
        unit: metricStatus === 'unscaled' ? 'arbitrary_unit' : unit,
      });
    }
    this._syncEyeHeight();
    const snapPoints = (spatial?.measurement_points ?? []).filter((p) => p?.position?.length === 3 && p.position.every(Number.isFinite));
    this._createTool({ unit, metricStatus }, snapPoints);

    this.measurements = normalizeMeasurements(result);
    for (const m of this.measurements) this.overlay.addMeasurement(m);
    this.overlay.setVisible(this.visibleToggle.checked);
    this._renderList();
  }

  _renderList() {
    this.listEl.replaceChildren();
    this.sectionEl.hidden = this.measurements.length === 0;
    for (const m of this.measurements) {
      const text = describeMeasurement(m);
      const li = document.createElement('li');
      li.dataset.measurement = m.id;
      li.dataset.status = m.metricStatus;

      const head = document.createElement('div');
      head.className = 'measurement-head';
      const title = document.createElement('span');
      title.className = 'measurement-label';
      title.textContent = m.label;
      const badge = document.createElement('span');
      badge.className = `badge badge-${m.metricStatus}`;
      badge.textContent = text.status;
      head.append(title, badge);

      const value = document.createElement('div');
      value.className = 'measurement-value';
      value.textContent = text.value;
      li.append(head, value);

      const error = document.createElement('div');
      error.className = 'measurement-error';
      error.textContent = text.error ?? '';
      error.hidden = !text.error;
      li.append(error);
      for (const warning of m.warnings) {
        const note = document.createElement('div');
        note.className = 'measurement-warning';
        note.textContent = warning.message;
        li.append(note);
      }
      if (m.points) {
        const show = document.createElement('button');
        show.type = 'button';
        show.className = 'link';
        show.textContent = 'Ver en el modelo';
        show.addEventListener('click', () => this.focus(m.id));
        li.append(show);
      }
      if (this.registerReference) li.append(this._referenceEditor(m, error));
      this.listEl.append(li);
    }
  }

  _referenceEditor(measurement, error) {
    const editor = document.createElement('details');
    editor.className = 'measurement-reference';
    const summary = document.createElement('summary');
    summary.textContent = measurement.mReal === null ? 'Registrar medida real' : 'Cambiar medida real';
    const form = document.createElement('form');
    form.autocomplete = 'off';
    const label = document.createElement('label');
    label.textContent = 'Medida real (m)';
    const input = document.createElement('input');
    input.inputMode = 'decimal';
    input.required = true;
    if (measurement.mReal !== null) input.value = heightFormat.format(measurement.mReal);
    label.append(input);
    const save = document.createElement('button');
    save.type = 'submit';
    save.textContent = 'Guardar';
    const status = document.createElement('output');
    status.setAttribute('role', 'status');
    form.append(label, save, status);
    editor.append(summary, form);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (save.disabled) return;
      const raw = input.value.trim();
      const meters = /^\d+(?:[.,]\d+)?$/.test(raw) ? Number(raw.replace(',', '.')) : NaN;
      if (!Number.isFinite(meters) || meters <= 0 || meters > 1000) {
        status.textContent = 'Introduce una medida en metros mayor que 0 y de hasta 1000 m.';
        return;
      }
      save.disabled = input.disabled = true;
      status.textContent = 'Guardando medida…';
      try {
        const result = await this.registerReference(measurement.id, meters);
        if (!editor.isConnected) return;
        const updated = normalizeMeasurements(result).find((m) => m.id === measurement.id);
        if (!updated || updated.mReal === null) {
          throw new ViewerError('REFERENCE_NOT_CONFIRMED', 'El backend no confirmó la medida real.');
        }
        measurement.mReal = updated.mReal;
        measurement.absoluteErrorM = updated.absoluteErrorM;
        measurement.relativeErrorPercent = updated.relativeErrorPercent;
        measurement.errorStatus = updated.errorStatus;
        error.textContent = describeMeasurement(measurement).error ?? '';
        error.hidden = !error.textContent;
        summary.textContent = 'Cambiar medida real';
        status.textContent = 'Medida real guardada.';
      } catch (cause) {
        if (editor.isConnected) {
          status.textContent = cause instanceof ViewerError ? cause.message : 'No se pudo conectar con el backend.';
        }
      } finally {
        save.disabled = input.disabled = false;
      }
    });
    return editor;
  }

  /** Resalta una medición y centra la vista de inspección en ella. */
  focus(id) {
    const mid = this.overlay?.midpoint(id);
    if (!mid) return;
    this.overlay.select(id);
    this.listEl.querySelectorAll('li').forEach((li) => li.classList.toggle('selected', li.dataset.measurement === id));
    if (this.mode !== 'walk') this.viewer.focusOn?.(mid);
  }

  _onUserMeasurement(state) {
    const points = state.points;
    this.overlay?.remove(USER_MEASUREMENT_ID);
    if (points.length === 0) {
      this.measureResult.textContent = '';
      this.measureHint.hidden = false;
    } else if (points.length === 1) {
      this.overlay?.add({ id: USER_MEASUREMENT_ID, start: points[0].position, end: points[0].position, text: 'Punto 1', status: state.metricStatus, kind: 'user' });
      this.measureHint.hidden = false;
      this.measureResult.textContent = 'Toca el segundo punto.';
    } else {
      this.overlay?.add({ id: USER_MEASUREMENT_ID, start: points[0].position, end: points[1].position, text: state.text, status: state.metricStatus, kind: 'user' });
      const corners = points.every((p) => p.snapId) ? ' · entre esquinas detectadas' : '';
      this.measureResult.textContent = `Distancia: ${state.text} · ${STATUS_LABELS[state.metricStatus]}${corners}`;
      this.measureHint.hidden = true;
    }
    this.measureResult.dataset.status = state.metricStatus;
  }

  /** @param {'inspect'|'walk'|'measure'} mode */
  setMode(mode) {
    this.message.textContent = '';
    try {
      this.viewer.setMode(mode);
    } catch (error) {
      this.message.textContent = error instanceof ViewerError ? error.message : 'No se pudo cambiar de modo.';
      return;
    }
    this._applyMode(mode);
  }

  _applyMode(mode) {
    this.mode = mode;
    for (const [name, button] of Object.entries(this.buttons)) button.setAttribute('aria-pressed', String(name === mode));
    this.root.dataset.mode = mode;
    this._syncMovementControls();
    this.eyeHeightForm.hidden = mode !== 'walk';
    this._syncEyeHeight();
    this.measureBar.hidden = mode !== 'measure';
    if (mode === 'measure') this.tool?.enable();
    else this.tool?.disable();
    if (mode !== 'measure') this.tool?.reset();
  }

  setMovementControlsBlocked(blocked) {
    this.movementControlsBlocked = blocked;
    this._syncMovementControls();
  }

  _syncMovementControls() {
    this.joystick.hidden = this.mode !== 'walk' || this.movementControlsBlocked;
    if (this.joystick.hidden) this._stopJoystick();
  }

  _syncEyeHeight() {
    const meters = this.result ? this.viewer.walkEyeHeightMeters : null;
    const available = Number.isFinite(meters);
    this.eyeHeightInput.disabled = this.eyeHeightApply.disabled = !available;
    this.eyeHeightInput.value = available
      ? heightFormat.format(meters * CENTIMETERS_PER_METER + EYE_BELOW_STATURE_CM) : '';
    this.eyeHeightInput.removeAttribute('aria-invalid');
    if (!available) {
      this.eyeHeightStatus.textContent = 'Requiere escala métrica y un suelo reconstruido.';
      return;
    }
    const notes = [];
    notes.push('La cámara queda 15 cm por debajo de la estatura.');
    if (this.result.metric_status === 'approximate') notes.push('Escala aproximada');
    if (this.result.spatial_result.surfaces.find((surface) => surface.kind === 'floor')?.inferred) notes.push('Suelo inferido');
    this.eyeHeightStatus.textContent = notes.join(' · ');
  }

  _applyEyeHeight() {
    if (this.eyeHeightInput.disabled) return;
    const input = this.eyeHeightInput.value.trim();
    const centimeters = /^\d+(?:[.,]\d+)?$/.test(input) ? Number(input.replace(',', '.')) : NaN;
    try {
      const cameraHeightCm = centimeters - EYE_BELOW_STATURE_CM;
      if (!Number.isFinite(cameraHeightCm) || cameraHeightCm <= 0) {
        throw new ViewerError('INVALID_PERSON_HEIGHT', 'La estatura debe ser mayor de 15 cm.');
      }
      this.viewer.setWalkEyeHeightMeters(cameraHeightCm / CENTIMETERS_PER_METER);
      this._syncEyeHeight();
      this.eyeHeightInput.blur();
    } catch (error) {
      if (!(error instanceof ViewerError)) throw error;
      this.eyeHeightInput.setAttribute('aria-invalid', 'true');
      this.eyeHeightStatus.textContent = error.message;
    }
  }

  /** Joystick virtual: arrastra el pomo para avanzar, retroceder y desplazarte lateralmente. */
  _bindJoystick() {
    const radius = () => (this.joystick.clientWidth || 120) / 2;
    let active = null;
    const move = (event) => {
      if (active !== event.pointerId) return;
      const rect = this.joystick.getBoundingClientRect();
      const r = radius();
      let dx = event.clientX - (rect.left + rect.width / 2);
      let dy = event.clientY - (rect.top + rect.height / 2);
      const length = Math.hypot(dx, dy);
      if (length > r) {
        dx = (dx / length) * r;
        dy = (dy / length) * r;
      }
      this.knob.style.transform = `translate(${dx}px, ${dy}px)`;
      this.viewer.walk?.setAxis(-dy / r, dx / r);
    };
    this._stopJoystick = () => {
      if (active === null) return;
      const pointerId = active;
      active = null;
      this.knob.style.transform = '';
      this.viewer.walk?.setAxis(0, 0);
      if (this.joystick.hasPointerCapture?.(pointerId)) this.joystick.releasePointerCapture(pointerId);
    };
    const end = (event) => {
      if (active === event.pointerId) this._stopJoystick();
    };
    this.joystick.addEventListener('pointerdown', (event) => {
      if (this.joystick.hidden || active !== null) return;
      active = event.pointerId;
      this.joystick.setPointerCapture?.(event.pointerId);
      move(event);
      event.preventDefault();
    });
    this.joystick.addEventListener('pointermove', move);
    this.joystick.addEventListener('pointerup', end);
    this.joystick.addEventListener('pointercancel', end);
    this.joystick.addEventListener('lostpointercapture', end);
  }

  dispose() {
    this.reset();
  }
}
