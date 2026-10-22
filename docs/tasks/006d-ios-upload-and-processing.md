# Task 006d — Cierre iOS, subida y seguimiento del job

> Task MVP. Requiere 003, 005, 006a y la API de 007.

## Objetivo

Completar desde iOS el flujo entre el final de la captura y la consulta del
resultado, sin ejecutar procesamiento pesado dentro de la app.

## Implementar

- revisión local de frames aceptados;
- comprobación previa de la referencia mediante 006b;
- subida reanudable por lotes;
- creación del job mediante `POST /scans/{scan_id}/process`;
- consulta periódica del job;
- presentación de errores explícitos;
- carga de `model.glb` y `result.json` cuando estén publicados.

## No implementar

- procesamiento COLMAP/Open3D en iOS;
- credenciales de R2 (ni claves de acceso ni secretos);
- RoomPlan, USDZ o RealityKit nativo.

## Criterios

- El usuario no debe tomar fotografías manualmente.
- Un fallo de red permite reanudar la subida sin duplicar frames.
- La UI distingue captura, procesamiento y publicación.
- Un resultado sin escala validada no se presenta como validado.

## Implementación

Código Swift **sin compilar** (no hay toolchain Swift en el entorno; ver
"No verificado"). Archivos en `ScanIt/Sources/ScanIt/`:

- `Networking/APIModels.swift`: modelos de respuesta (`ScanResponse`,
  `JobResponse`, `Measurement`, `MeasurementsResponse`, `ModelsResponse`…) y las
  etiquetas de interfaz (`Escala por referencia` / `Escala aproximada` / `Sin
  escala`, `MVP-SCOPE` §6).
- `Networking/FrameUploadPayload.swift`: metadatos de frame y cuerpo
  `multipart/form-data`. Conversión explícita de matrices: ARKit las entrega
  column-major (`CapturedFrameMetadata`) y el contrato pide filas, con el elemento
  (r, c) en `flat[c * n + r]`. Sin cambio de ejes (sigue cámara-a-mundo ARKit).
  Las claves JSON se fijan con `CodingKeys`; la conversión automática a
  snake_case rompe acrónimos (`markerIDs` → `marker_i_ds`).
- `Networking/ScanItAPIEndpoints.swift`: `createScan`, `putMetricReference`,
  `getScan`, `uploadFrames`, `createJob`, `getJob`, `getMeasurements`, `getModels`.
  Los errores llegan como `ScanItAPIError` (`server` con `error_code`,
  `transport`); no hay fallbacks silenciosos.
- `Networking/UploadPlanner.swift`: lotes (10 por petición), subconjunto para la
  comprobación previa (40 frames repartidos por timestamp) e intervalo de
  consulta; todo ajustable en `UploadConfiguration`. `DeviceInfo` para `POST /scans`.
- `ScanSession/ScanProcessingFlow.swift`: máquina de estados `preparing →
  uploadingCheckSubset → (referenceReview) → uploading → startingJob → processing
  → finished | failed`. Cada paso es idempotente; `retry()` tras un fallo de red
  reanuda: `received_frame_ids` evita reenviar frames y `latest_job` evita crear
  un segundo job. Solo los fallos de red son reintentables.
- `ScanSession/ReviewView.swift`, `FlowViews.swift`: revisión local (conteo por
  zona, tamaño, miniaturas), subida con progreso, procesamiento, errores
  explícitos y resultado con estado métrico, publicación y mediciones (valor,
  unidad, `aprox.`, advertencias, `M_real` y error si existen).
- `ContentView.swift`: "Revisar y enviar" (solo con `canFinish`) → revisión →
  subida → procesamiento → resultado. `Info.plist`: `SCANIT_API_BASE_URL` (vacía),
  `NSLocalNetworkUsageDescription` y `NSAllowsLocalNetworking` (HTTP en red
  local, solo desarrollo).

Flujo con referencia (`use_reference`): se crea el escaneo, se registra la
referencia, se sube el subconjunto y se llama a `metric-reference/check`. Si es
suficiente, se suben los demás frames. Si no, la app **ofrece repetir el
recorrido** (nuevo `scan_id`, conservando la referencia) o **continuar sin escala
validada** (ambas confirmadas). Si se continúa, el backend nunca deja el
escaneo como `validated`: `cap_after_failed_precheck` rebaja la escala a
`approximate` con el motivo `PRECHECK_INSUFFICIENT` (Task 011), y la app muestra
ese estado.

Limitaciones asumidas:

- La carga de `model.glb` y `result.json` desde R2 queda para las Tasks
  013-014: `GET /models` devuelve `storage_key` y una URL prefirmada por artefacto
  (Task 012b). Hoy la app consulta `/models` y muestra el estado de publicación; el resultado se presenta con
  las mediciones del backend local.
- Limitación del MVP (confirmada): el `scan_id` vive solo en memoria. Una subida
  puede reanudarse durante la misma ejecución de la app (corte de red), pero
  cerrar la app a mitad de una subida pierde la sesión.
- Mientras la 011 no exista, el job termina en `FAILED / PIPELINE_NOT_IMPLEMENTED`
  y la app lo muestra como error explícito.
- Un escaneo abandonado al repetir queda huérfano en el backend.
- Sin pantalla para registrar `M_real` (no está en esta task).

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 89 tests (~75 s)
cd ScanIt && xtool dev build && xtool dev                      # no ejecutable aquí
```

Backend para el iPhone (red local de desarrollo, nunca expuesto a Internet):

```bash
cd backend && source .venv/bin/activate
uvicorn scanit.app:create_app --factory --host 0.0.0.0 --port 8000   # en una terminal
python -m scanit.worker                                              # en otra
```

Fijar `SCANIT_API_BASE_URL` en `ScanIt/Info.plist` a `http://<IP de Windows en la
LAN>:8000` (no `localhost`) y reenviar el puerto de Windows a WSL2 si hace falta.

Verificado: 5 tests nuevos en `backend/tests/test_ios_contract.py` que fijan lo
que el Swift envía y espera: el `multipart` byte a byte, la conversión
column-major → filas, los cuerpos de `POST /scans` y `PUT /metric-reference`, la
reanudación (reenviar un lote da `already_received`) y que las respuestas
contienen todas las claves que decodifican los modelos Swift (incluidos los
campos opcionales como `null`).

Esperado en el iPhone: tras una captura suficiente aparece "Revisar y enviar";
la revisión muestra los frames; "Subir y procesar" sube por lotes con progreso;
con referencia insuficiente se ofrece repetir; apagar la red durante la subida
muestra un error con "Reintentar" que continúa sin duplicar; hoy el job termina
con `PIPELINE_NOT_IMPLEMENTED` hasta la Task 011.

**No verificado:** el código Swift no se compiló ni se ejecutó (sin toolchain en
este entorno; revisado solo a mano contra Swift 6), nada se probó en el iPhone ni
con el backend real en la red local (ATS, permiso de red local, IP de WSL2), y la
reproducción en Python del `multipart` es una réplica del diseño de bytes, no el
código Swift.
