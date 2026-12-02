/**
 * Mediciones de `result.json` (docs/specs/06-measurement-and-error.md y
 * `GET /measurements`, ya con `m_real` y error aplicados por el backend). Este módulo
 * conserva sus valores, errores y unidades. Para la cota de altura de resultados
 * sin extremos, sitúa la línea sobre las superficies de la reconstrucción.
 */

import { pointInPolygon } from './navigation.js';

export const STATUS_LABELS = {
  validated: 'Escala por referencia',
  approximate: 'Escala aproximada',
  unscaled: 'Sin escala',
};

const STATUSES = Object.keys(STATUS_LABELS);

const isPoint = (value) => Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);

function roomHeightPoints(measurement, surfaces) {
  if (measurement.measurement_id !== 'room-height' || !Array.isArray(surfaces)) return null;
  const floor = surfaces.find((surface) => surface?.kind === 'floor' && surface.id === 'floor-1')?.vertices;
  const ceiling = surfaces.find((surface) => surface?.kind === 'ceiling' && surface.id === 'ceiling-1')?.vertices;
  const horizontal = (vertices) => Array.isArray(vertices) && vertices.length >= 3
    && vertices.every((point) => isPoint(point) && point[1] === vertices[0][1]);
  if (!horizontal(floor) || !horizontal(ceiling) || ceiling[0][1] <= floor[0][1]) return null;

  // La envolvente cerrada comparte las esquinas del suelo y del techo.
  const anchor = floor.find(([x, , z]) => ceiling.some(([cx, , cz]) => cx === x && cz === z))
    ?? floor.find(([x, , z]) => pointInPolygon(x, z, ceiling))
    ?? ceiling.find(([x, , z]) => pointInPolygon(x, z, floor));
  if (!anchor) return null;
  const [x, , z] = anchor;
  return { start: [x, floor[0][1], z], end: [x, ceiling[0][1], z] };
}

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
      points: isPoint(start) && isPoint(end) ? { start, end } : roomHeightPoints(raw, result?.spatial_result?.surfaces),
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
