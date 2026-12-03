# Task 016c — Validar la orientación antes de MVS

La orientación de la Task 009 se calcula a partir de las poses de ARKit y del
modelo disperso principal de COLMAP. La validación se ejecuta al terminar SfM,
antes de iniciar MVS, en los tres modos del modelo.

Se conserva el código `GRAVITY_INCONSISTENT` cuando la dispersión media supera
`gravity_max_mean_spread_deg` y `GRAVITY_NOT_ESTIMABLE` cuando faltan poses.
El job falla en la etapa `sfm`, conserva los diagnósticos del modelo disperso
y evita ejecutar MVS. Se mantienen el cálculo, sus unidades y los estados
métricos existentes. El flujo para reanudar la captura se especifica aparte.

## Validación

- Reproducción en memoria con `poses.json` y metadatos de un escaneo guardado,
  sustituyendo la ejecución de SfM por esas poses y MVS por un espía. Resultado:
  `GRAVITY_INCONSISTENT` en `sfm` (30,6° de media frente a 15°), resumen de SfM
  disponible y cero llamadas a MVS.
- `cd backend && .venv/bin/python -m pytest tests/test_worker_colmap.py tests/test_geometry.py`:
  cubre la regresión de orden de etapas, la orientación y los flujos existentes.
- `git -c core.whitespace=cr-at-eol diff --check -- backend docs/tasks`: sin errores.
- La prueba de fallo temprano no requiere GPU, iPhone ni R2.
