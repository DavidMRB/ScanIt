/**
 * Metadatos informativos de `result.json` (solo lectura). No se calculan ni se
 * muestran mediciones: eso corresponde a las Tasks 014/015. Sí se indica el
 * estado de calibración, porque un modelo disponible no implica mediciones
 * validadas (`docs/specs/09-web-application.md`).
 */

const METRIC_LABELS = {
  validated: 'Escala por referencia',
  approximate: 'Escala aproximada',
  unscaled: 'Sin escala',
};

const RECONSTRUCTION_LABELS = {
  colmap_sfm: 'COLMAP (SfM, nube dispersa) + Open3D',
  'colmap_sfm+mvs': 'COLMAP (SfM + MVS denso) + Open3D',
};

const SCALE_SOURCE_LABELS = {
  aruco_scan: 'Referencia ArUco del escaneo',
  arkit_estimated: 'ARKit (estimada)',
  unscaled: 'Ninguna',
};

/**
 * @param {any} result  contenido de result.json
 * @returns {{ metricStatus: string, rows: Array<[string, string]>, notes: string[] }}
 */
export function describeResult(result) {
  if (!result || typeof result !== 'object' || typeof result.metric_status !== 'string') {
    throw new Error('result.json no cumple el contrato.');
  }
  const unit = result.spatial_result?.coordinate_system?.unit;
  const metric = result.metric_status;
  const notes = [];
  if (metric !== 'validated') {
    notes.push('Las mediciones de este modelo no están validadas.');
  }
  if (unit === 'arbitrary_unit') {
    notes.push('Sin escala métrica: las coordenadas están en unidades arbitrarias, no en metros.');
  }
  for (const warning of Array.isArray(result.warnings) ? result.warnings : []) {
    if (warning?.message) notes.push(String(warning.message));
  }
  return {
    metricStatus: metric,
    rows: [
      ['Método de reconstrucción', RECONSTRUCTION_LABELS[result.provenance?.reconstruction] ?? String(result.provenance?.reconstruction ?? 'desconocido')],
      ['Fuente de escala', SCALE_SOURCE_LABELS[result.scale_source] ?? String(result.scale_source)],
      ['Estado de calibración', String(result.calibration_status)],
      ['Estado métrico', METRIC_LABELS[metric] ?? metric],
      ['Unidad', unit === 'm' ? 'metros' : unit === 'arbitrary_unit' ? 'unidades arbitrarias' : String(unit ?? 'desconocida')],
    ],
    notes,
  };
}
