# Task 006b — Detección ArUco y comprobación previa

> Parte de la Task 006. Requiere 006a y la API base de la Task 007.

## Implementar

- detección ArUco con OpenCV en un subconjunto de frames;
- asociación de observaciones con `frame_id`, timestamp y pose;
- validación de número de observaciones y ángulos;
- endpoint `/scans/{scan_id}/metric-reference/check`;
- cliente iOS para mostrar si la referencia aparece suficientemente.

## Resultado

La respuesta debe indicar si se puede cerrar el escaneo, las observaciones
encontradas y las razones explícitas cuando no sea suficiente.

## Implementación

Decisiones cerradas por el usuario: referencia suficiente = al menos 2
marcadores ArUco válidos (`DICT_4X4_50`, IDs distintos, detección/geometría
válida), vistos en varios frames del recorrido con detección consistente y
con evidencia de escala estable. Sin umbrales de cobertura porcentual ni de
precisión final. Si la evidencia no basta, el escaneo queda `UNCALIBRATED`; no
se inventa escala.

Backend (`backend/scanit/`):

- `aruco.py`: detección OpenCV con refinamiento subpíxel, pose por PnP con el
  lado impreso real, asociación con `frame_id`, timestamp y pose ARKit.
  Conversión documentada: cámara OpenCV (x, y, z) → cámara ARKit (x, −y, −z) →
  mundo con `camera_transform` (cámara-a-mundo; `values` son las filas).
  Se descartan marcadores repetidos en un frame (ambiguos), IDs ajenos a la
  board y detecciones de baja calidad; todo se informa en `ignored`.
- `reference_check.py`: criterios por marcador (frames, dispersión del punto de
  vista, consistencia de posición) y coherencia entre marcadores (distancia
  estimada vs. la registrada). Motivos explícitos con `code`.
- `POST /scans/{id}/metric-reference/check`: cuerpo opcional `{frame_ids}`
  (si falta, subconjunto repartido por timestamp, máx. `check_max_frames`). Solo
  con `use_reference` (409 `METRIC_REFERENCE_NOT_ENABLED`) y frames subidos
  (409 `NO_FRAMES_UPLOADED`). Guarda las observaciones y el resultado
  (idempotente) y fija `calibration_status`: `REFERENCE_DETECTED` o
  `UNCALIBRATED`. **No** cambia `scale_source` (sigue `unscaled` hasta 006c).
- Umbrales provisionales en `config.py` (frames mínimos por marcador 3,
  dispersión de vista 10°, RMS de posición 0,10 m, diferencia de separación
  15 %, lado aparente 20 px, reproyección 3 px). Son criterios de consistencia
  sin calibrar con datos reales.

iOS: `Networking/ReferenceCheckAPI.swift` (`checkMetricReference`) y
`ReferenceCheckResultView`, que muestra si es suficiente y los motivos.
Supuestos: los marcadores requeridos son los dos primeros `marker_ids` de la
board; el flujo "subir subconjunto → comprobar" lo conecta la Task 006d (que
también debe convertir `camera_transform` de column-major a filas al subir).

Hallazgo: `SOLVEPNP_IPPE_SQUARE` en OpenCV 5.0.0 dio ~40 px de error de
reproyección en vistas fronto-paralelas descentradas; se usa SQPNP + LM.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 36 tests
```

Verificado: 36 tests, incluidos 8 con una escena sintética (dos marcadores
reales generados con OpenCV, proyectados con poses ARKit) para los casos
suficiente, segundo marcador ausente, pocos frames, mismo punto de vista,
separación registrada errónea, ID ajeno, subconjunto y precondiciones.

No verificado: imágenes reales del iPhone (impresión, iluminación, desenfoque),
el ajuste de los umbrales, ni la compilación del código Swift (sin toolchain).
