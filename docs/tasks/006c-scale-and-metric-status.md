# Task 006c — Escala y estado métrico

> Parte de la Task 006. Requiere 006b, COLMAP y el contrato de
> `docs/contracts/spatial-result.md`.

## Implementar

- estimación de escala vinculada al `scan_id`;
- `scale_source`;
- `calibration_status`;
- `metric_status`;
- validación de consistencia configurable;
- rechazo explícito de observaciones insuficientes.

## Regla

La escala nunca se reutiliza desde otro escaneo. Sin referencia válida, el
resultado debe ser `approximate` o `unscaled`, nunca `validated`.

## Implementación

Decisión cerrada por el usuario: tres niveles de estado. Umbrales provisionales
y configurables en `config.py` (`scale_*`, más `min_frames_per_marker` de 006b).

Backend (`backend/scanit/`):

- `scale.py`: `estimate_scale`. Detecta los dos marcadores requeridos
  (`marker_ids[:2]`) en las imágenes que COLMAP registró, triangula sus 4
  esquinas (DLT) con las poses de `poses.json` y descarta una a una las vistas
  con error de reproyección alto. `scale_factor` = separación real entre
  centros / separación en unidades COLMAP (metros por unidad COLMAP). Comprobación
  cruzada: lado impreso / lado triangulado por marcador.
- Estados: marcador no detectado o no trianguable → `UNCALIBRATED` + `unscaled`
  (sin factor); escala calculable pero con pocos frames, ángulo de triangulación
  bajo, reproyección alta o discrepancia > 10 % → `REFERENCE_DETECTED` +
  `aruco_scan` (`approximate`); todo consistente → `VALIDATED` + `aruco_scan`
  (`validated`); discrepancia > 50 % → `INVALID` + `unscaled`, con
  `candidate_scale_factor` solo informativo. `metric_status` sale de
  `derive_metric_status`.
- `worker.py`: `scale_stage` (estado de job `SCALING`) tras la reconstrucción.
  Escribe `jobs/<job_id>/scale.json` y guarda el resultado en la tabla
  `scale_results` (una fila por `scan_id`, se reemplaza al reprocesar) junto con
  `scale_source` y `calibration_status` del escaneo. Con `defer_reference` el
  resultado es `unscaled` (`REFERENCE_DEFERRED`). Una referencia insuficiente no
  falla el job; una imagen ilegible o `poses.json` ausente sí (`FRAME_IMAGE_UNREADABLE`,
  `POSES_NOT_FOUND`).
- Conversión: las esquinas en píxeles y las poses COLMAP (mundo-a-cámara, ejes
  OpenCV) se usan tal cual; no se convierte a `scanit-right-handed-y-up` (Task 009).
  La escala no se aplica a la geometría aquí: la aplica la Task 009.
- El job sigue terminando en `FAILED` / `PIPELINE_NOT_IMPLEMENTED` hasta 009-011.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 62 tests (~45 s)
```

Verificado: 62 tests, 11 nuevos en `tests/test_scale.py` con marcadores ArUco
reales renderizados y poses COLMAP fabricadas con una similitud conocida
(escala 0,37, giro y traslación): factor recuperado con error < 3 %; marcador
ausente, pocos frames, discrepancia moderada (`approximate`) y grave
(`INVALID`), sin línea base, rechazo de vista atípica en la triangulación,
persistencia por escaneo y modo `defer_reference`.

No verificado: escala con SfM real de COLMAP sobre un escaneo del iPhone
(las poses de los tests son sintéticas, sin ruido de SfM), ajuste de los
umbrales con datos reales (punto de control de la sección 11) y MVS (sin CUDA).
