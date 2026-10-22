# Task 010 — Mediciones, referencias reales y error

## Specs
- 06-measurement-and-error.md
- 05-3d-reconstruction.md

## Tipo
**MVP / medición**

## Objetivo

Implementar una capa de medición independiente del método de reconstrucción y permitir comparar contra medidas físicas reales.

## Implementar

- selección de puntos/superficies;
- distancias;
- dimensiones de paredes/segmentos;
- altura;
- diagonales;
- registro de `M_real`;
- error absoluto;
- error relativo;
- `scale_source`;
- `calibration_status`;
- confianza/estado de calidad;

## Referencia real

Crear una estructura para que el usuario o protocolo de validación registre una medida física conocida antes de calcular error.

## Fórmulas

```text
E_abs = |M_scan - M_real|
E_% = |M_scan - M_real| / M_real × 100
```

## Criterios

- Las fórmulas son reproducibles.
- Un resultado sin escala validada se marca como no validado.
- Una referencia real queda asociada a la medición.
- Los resultados consumen la geometría fotogramétrica del MVP.

## Implementación

`backend/scanit/measurements.py` (capa independiente del método de
reconstrucción), `measuring_stage` en `worker.py` (estado `MEASURING`),
`JobStore.replace_measurements` y `GET /measurements` con el error aplicado.

- Mediciones automáticas: `wall-N-length`, `room-height` (suelo a techo),
  `diagonal-corner-A-corner-B` (solo con exactamente 4 esquinas y entre esquinas
  que no comparten pared). No se fuerza largo y ancho.
- Puntos seleccionados: `measure_between(spatial_result, punto_a, punto_b, ...)`
  sobre `measurement_points`, id `distance-<a>-<b>`. Es una función de la capa;
  no hay endpoint porque el contrato de API no lo incluye (el visor, Tasks
  013/015, mide en cliente y registra `m_real` con ese id).
- Campos de cada medición: `measurement_id`, `type`, `value`, `unit`, `value_m`,
  `points`, `surface_ids`, `source`, `scale_source`, `calibration_status`,
  `metric_status`, `confidence`, `confidence_reasons`, `warnings`.
- Unidad y estado: `unit` sigue a `coordinate_system.unit`. `value_m` y el error
  existen solo con unidad `m` (`validated` o `approximate`). Las medidas
  `approximate` y `unscaled` **se conservan** con su etiqueta y su advertencia
  (`APPROXIMATE_SCALE`, `NO_METRIC_SCALE`, `REFERENCE_INVALID`). Una unidad
  incoherente con el estado de escala falla con `INCONSISTENT_UNIT_AND_SCALE`.
- Confianza (`high`/`medium`/`low`): mínimo entre la del estado métrico
  (`validated` → high, `approximate` → medium, `unscaled` → low) y la de la
  geometría (extremos en esquinas → high; `observed_extent` → low). Es una
  heurística de ScanIt, no una probabilidad.
- `m_real`: se registra con `POST /measurement-references` (antes o después de
  que exista la medición) y se asocia por `measurement_id`; vale el más reciente.
  El error se calcula al leer `GET /measurements`:
  `E_abs = |M_scan - M_real|`, `E_% = E_abs / M_real × 100`. Campos añadidos:
  `m_real`, `reference_id`, `absolute_error_m`, `relative_error_percent`,
  `error_status` (`no_reference`, `computed`, `not_computable_no_metric_scale`).
  Un error sobre una medida `approximate` se calcula y queda etiquetado como tal.
- Reprocesar sustituye las mediciones y conserva las referencias.
- `GET /measurements` añade `calibration_status` a la respuesta.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 84 tests (~80 s)
```

Verificado: 84 tests, 14 nuevos en `tests/test_measurements.py`: habitación
rectangular a mano (paredes, altura, 2 diagonales), los tres estados métricos
(más `INVALID`), confianza, fórmulas con el ejemplo de la spec 06
(3,17 vs 3,20 → 0,03 m y 0,9375 %), referencia más reciente, referencia
anterior a la medición, error no calculable sin escala, `measure_between`,
mediciones sobre la salida real de `process_geometry` (±2 %) y el flujo
API → worker → COLMAP real, que deja 4 longitudes sin escala etiquetadas.

No verificado: mediciones sobre un escaneo real del iPhone ni el error contra
cinta o medidor láser; eso es el punto de control de la sección 11.
