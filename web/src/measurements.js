/**
 * Mediciones de `result.json` (docs/specs/06-measurement-and-error.md y
 * `GET /measurements`, ya con `m_real` y error aplicados por el backend). Este módulo
 * solo las normaliza y las presenta: el visor no calcula errores de las mediciones del
 * backend ni inventa unidades. Un modelo disponible no implica mediciones validadas:
 * cada una lleva su estado métrico.
 */

export const STATUS_LABELS = {
  validated: 'Escala por referencia',
  approximate: 'Escala aproximada',
  unscaled: 'Sin escala',
};

const STATUSES = Object.keys(STATUS_LABELS);

const isPoint = (value) => Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);

/**
 * @typedef {object} OverlayMeasurement
 * @property {string} id
 * @property {string} type
 * @property {string} label
 * @property {number} value          en la unidad de `unit`
 * @property {string} unit           `m` o `arbitrary_unit`
 * @property {'validated'|'approximate'|'unscaled'} metricStatus
 * @property {string} confidence
 * @property {{ start: number[], end: number[] } | null} points
 * @property {number | null} mReal
 * @property {number | null} absoluteErrorM
 * @property {number | null} relativeErrorPercent
 * @property {string} errorStatus
 * @property {Array<{ code: string, message: string }>} warnings
 */

/**
 * Mediciones válidas de un `result.json`; descarta las que no cumplen el contrato en vez de
 * mostrar datos dudosos.
 * @param {any} result
 * @returns {OverlayMeasurement[]}
 */
export function normalizeMeasurements(result) {
  const list = Array.isArray(result?.measurements) ? result.measurements : [];
  const out = [];
  for (const raw of list) {
    if (!raw || typeof raw.measurement_id !== 'string' || !Number.isFinite(raw.value)) continue;
    const status = STATUSES.includes(raw.metric_status) ? raw.metric_status : 'unscaled';
    const start = raw.points?.start;
    const end = raw.points?.end;
    out.push({
      id: raw.measurement_id,
      type: String(raw.type ?? ''),
      label: String(raw.label ?? raw.measurement_id),
      value: raw.value,
      unit: raw.unit === 'm' ? 'm' : 'arbitrary_unit',
      metricStatus: status,
      confidence: String(raw.confidence ?? ''),
      points: isPoint(start) && isPoint(end) ? { start, end } : null,
      mReal: Number.isFinite(raw.m_real) ? raw.m_real : null,
      absoluteErrorM: Number.isFinite(raw.absolute_error_m) ? raw.absolute_error_m : null,
      relativeErrorPercent: Number.isFinite(raw.relative_error_percent) ? raw.relative_error_percent : null,
      errorStatus: String(raw.error_status ?? 'no_reference'),
      warnings: (Array.isArray(raw.warnings) ? raw.warnings : [])
        .filter((w) => w && typeof w.message === 'string')
        .map((w) => ({ code: String(w.code ?? ''), message: w.message })),
    });
  }
  return out;
}

/** `3.172 m` o `3.172 u.a.` (unidades arbitrarias: sin escala métrica). */
export function formatDistance(value, unit, digits = 3) {
  return `${value.toFixed(digits)} ${unit === 'm' ? 'm' : 'u.a.'}`;
}

/**
 * Textos de una medición para el panel y las etiquetas 3D.
 * @param {OverlayMeasurement} m
 */
export function describeMeasurement(m) {
  const approx = m.metricStatus === 'approximate' ? ' (aprox.)' : '';
  const value = m.unit === 'm' ? `${formatDistance(m.value, 'm')}${approx}` : `${formatDistance(m.value, 'arbitrary_unit')} (sin escala)`;
  let error = null;
  if (m.errorStatus === 'computed' && m.mReal !== null && m.absoluteErrorM !== null && m.relativeErrorPercent !== null) {
    error = `M_real ${m.mReal.toFixed(3)} m · error ${m.absoluteErrorM.toFixed(3)} m (${m.relativeErrorPercent.toFixed(2)} %)`;
  } else if (m.mReal !== null) {
    error = `M_real ${m.mReal.toFixed(3)} m registrada; el error no se puede calcular sin escala métrica`;
  }
  return {
    value,
    status: STATUS_LABELS[m.metricStatus],
    // Texto corto para la etiqueta sobre el modelo.
    tag: `${m.label}: ${value}`,
    error,
  };
}
