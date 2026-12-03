import { describe, expect, it } from 'vitest';
import { describeMeasurement, formatDistance, normalizeMeasurements, STATUS_LABELS } from '../src/measurements.js';
import { fixture } from './helpers.js';

const result = (name) => JSON.parse(fixture(name).toString());
const byId = (list) => Object.fromEntries(list.map((m) => [m.id, m]));

describe('mediciones del result.json (contrato del backend)', () => {
  it('normaliza las mediciones reales del backend con sus puntos, estado y error', () => {
    const list = byId(normalizeMeasurements(result('result-validated.json')));
    expect(Object.keys(list)).toEqual(['wall-1-length', 'wall-2-length', 'wall-3-length', 'wall-4-length', 'room-height', 'diagonal-corner-1-corner-3', 'diagonal-corner-2-corner-4']);
    const wall = list['wall-1-length'];
    expect(wall).toMatchObject({ type: 'length', unit: 'm', metricStatus: 'validated', mReal: 4.05, errorStatus: 'computed' });
    expect(wall.value).toBeCloseTo(4);
    expect(wall.absoluteErrorM).toBeCloseTo(0.05);
    expect(wall.relativeErrorPercent).toBeCloseTo(1.2346, 3);
    expect(wall.points.start).toEqual([0, 0, 0]);
    expect(list['room-height'].points).toEqual({ start: [0, 0, 5], end: [0, 2.5, 5] });
    expect(list['wall-2-length'].mReal).toBeNull();
  });

  it('mantiene la altura en el panel cuando las superficies carecen de un anclaje vertical', () => {
    const data = result('result-validated.json');
    const ceiling = data.spatial_result.surfaces.find((surface) => surface.kind === 'ceiling');
    ceiling.vertices = ceiling.vertices.map(([x, y, z]) => [x + 10, y, z]);
    expect(byId(normalizeMeasurements(data))['room-height']).toMatchObject({ value: 2.5, points: null });
  });

  it('descarta lo que no cumple el contrato en vez de mostrar datos dudosos', () => {
    const list = normalizeMeasurements({
      measurements: [
        null, { measurement_id: 'sin-valor' }, { measurement_id: 'nan', value: Number.NaN }, { value: 1 },
        { measurement_id: 'ok', value: 2, unit: 'm', metric_status: 'inventado', points: { start: [0, 0], end: [1, 1, 1] } },
      ],
    });
    expect(list).toHaveLength(1);
    expect(list[0]).toMatchObject({ id: 'ok', metricStatus: 'unscaled', points: null });   // estado desconocido = sin escala
    expect(normalizeMeasurements({})).toEqual([]);
    expect(normalizeMeasurements(null)).toEqual([]);
  });

  it('formatea metros y unidades arbitrarias sin confundirlas', () => {
    expect(formatDistance(3.1724, 'm')).toBe('3.172 m');
    expect(formatDistance(3.1724, 'arbitrary_unit')).toBe('3.172 u.a.');
    expect(formatDistance(3.1724, 'xx')).toBe('3.172 u.a.');
  });

  it('una medición validada muestra su valor, su estado y su error frente a M_real', () => {
    const wall = byId(normalizeMeasurements(result('result-validated.json')))['wall-1-length'];
    expect(describeMeasurement(wall)).toEqual({
      value: '4.000 m',
      status: 'Escala por referencia',
      tag: 'Longitud de wall-1: 4.000 m',
      error: 'M_real 4.050 m · error 0.050 m (1.23 %)',
    });
  });

  it('una medición aproximada se marca como aproximada y conserva su error', () => {
    const height = byId(normalizeMeasurements(result('result-approximate.json')))['room-height'];
    const text = describeMeasurement(height);
    expect(text.value).toBe('2.500 m (aprox.)');
    expect(text.status).toBe('Escala aproximada');
    expect(text.error).toContain('error 0.100 m (4.17 %)');
    expect(height.warnings.map((w) => w.code)).toEqual(['APPROXIMATE_SCALE']);
  });

  it('una medición sin escala va en unidades arbitrarias y su error no es calculable', () => {
    const height = byId(normalizeMeasurements(result('result-unscaled.json')))['room-height'];
    const text = describeMeasurement(height);
    expect(text.value).toBe('2.500 u.a. (sin escala)');
    expect(text.status).toBe('Sin escala');
    expect(text.error).toBe('M_real 2.400 m registrada; el error no se puede calcular sin escala métrica');
    expect(height.absoluteErrorM).toBeNull();
    expect(height.warnings[0].code).toBe('NO_METRIC_SCALE');
    expect(STATUS_LABELS).toEqual({ validated: 'Escala por referencia', approximate: 'Escala aproximada', unscaled: 'Sin escala' });
  });

  it('sin M_real no hay línea de error', () => {
    const wall = byId(normalizeMeasurements(result('result-validated.json')))['wall-2-length'];
    expect(describeMeasurement(wall).error).toBeNull();
  });
});
