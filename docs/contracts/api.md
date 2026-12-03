# Contrato de API del MVP

Base local configurable mediante `SCANIT_API_BASE_URL`.

| Método | Ruta | Propósito |
|---|---|---|
| POST | `/scans` | Crear un escaneo |
| GET | `/scans/{scan_id}` | Consultar un escaneo |
| POST | `/scans/{scan_id}/frames` | Subir un lote de frames |
| PUT | `/scans/{scan_id}/metric-reference` | Registrar la configuración de referencia o posponerla |
| POST | `/scans/{scan_id}/metric-reference/check` | Comprobar la referencia antes de cerrar |
| POST | `/scans/{scan_id}/process` | Crear un job asíncrono |
| GET | `/scans/{scan_id}/jobs/{job_id}` | Consultar el job |
| GET | `/scans/{scan_id}/measurements` | Obtener mediciones |
| POST | `/scans/{scan_id}/measurement-references` | Registrar `m_real` |
| POST | `/scans/{scan_id}/measurements/reference` | Registrar `m_real` en una cota existente desde el visor web autorizado |
| PUT | `/scans/{scan_id}/finishes` | Guardar el diseño editable de un modelo de Estructura |
| PUT | `/scans/{scan_id}/furniture` | Guardar la distribución de muebles |
| POST | `/scans/{scan_id}/edit-sessions` | Solicitar autorización web de edición |
| GET | `/scans/{scan_id}/edit-sessions/{session_id}` | Consultar la autorización de la sesión |
| POST | `/scans/{scan_id}/edit-sessions/{session_id}/approve` | Confirmar el QR desde el iPhone de origen |
| GET | `/scans/{scan_id}/models` | Obtener artefactos finales |
| GET | `/health` | Comprobar que el backend responde ("Probar conexión" de la app) |
| GET | `/calibration-board/sheet.pdf` | Hoja imprimible de la ScanIt Calibration Board |

`PUT /metric-reference` registra la decisión del usuario (`use_reference` o
`defer_reference`) y, si corresponde, las dimensiones conocidas de la board.
`POST /metric-reference/check` analiza un subconjunto de frames y no cambia
por sí solo la escala.

El campo JSON de una referencia física es `m_real`; `M_real` es solo la
notación matemática usada en la documentación.

La especificación OpenAPI generada por FastAPI será la fuente ejecutable de
tipos y validaciones. Las rutas no incluidas en esta tabla no forman parte del
MVP.

Errores: JSON con `error_code`, `message` y, cuando corresponda, `details`.
Usar `400` para datos inválidos, `404` para recursos inexistentes, `409` para
conflictos de estado y `500` solo para errores no recuperables.

## Modo del modelo

`POST /scans/{scan_id}/process` acepta `{"parameters": {"model_mode": "structure"}}`:

| `model_mode` | Modelo | Procesamiento |
|---|---|---|
| `structure` (por defecto) | Habitación cerrada: suelo, techo y paredes | Rápido: no ejecuta el MVS (usa la nube dispersa) ni la malla de Poisson |
| `detail` | Malla densa con el detalle de muebles y objetos | Ejecuta el MVS (requiere COLMAP con CUDA); mucho más lento |
| `both` | Las dos capas | El más lento |

Un valor distinto devuelve `400` (`INVALID_JOB_PARAMETERS`). El modo por defecto del servidor es
`SCANIT_MODEL_MODE`. Un `run_mvs` explícito en `parameters` prevalece sobre el MVS implícito del modo.
El resultado indica el modo en `model.mode` y `model.layers` (ver `storage-and-result.md`).

### Alinear paredes (`align_walls`)

Las apps actualizadas envían `parameters.room_shape` con `auto`, `rectangular`
o `irregular`. El parámetro explícito tiene precedencia sobre `align_walls`, que
se conserva para clientes anteriores. Las tres opciones fijan el rumbo del
resultado a una pared detectada. Solo `rectangular` solicita enderezar las
esquinas si el recinto detectado es compatible. Véase la Task 015d.

`parameters.align_walls` (booleano, opcional) es el interruptor de la app. Con `true`, las paredes que se
desvían menos de `shell_align_switch_deg` (20° por defecto) de los ejes dominantes de la habitación se
enderezan, de modo que las esquinas quedan a 90° y las paredes opuestas paralelas; las que se desvían más no
se tocan. Con `false` se respeta lo observado, y sin el parámetro manda el valor del servidor
(`shell_orthogonalize_deg`, 0 = desactivado). Es útil en habitaciones rectangulares; en una habitación
irregular conviene dejarlo apagado. Si se aplica, el resultado lleva el aviso `WALLS_ALIGNED` y
`geometry.quality.shell.alignment` indica qué paredes se giraron y cuántos grados.

## Mediciones

`GET /scans/{scan_id}/measurements` devuelve `scale_source`,
`calibration_status`, `metric_status`, `measurements` y `references`. Cada
medición lleva `measurement_id`, `type` (`length`, `height`, `diagonal`,
`distance`), `value`, `unit` (`m` o `arbitrary_unit`), `value_m` (`null` sin
escala métrica), `metric_status`, `confidence`, `warnings` y, si hay referencia,
`m_real`, `absolute_error_m`, `relative_error_percent` y `error_status`.

Identificadores: `wall-N-length`, `room-height`,
`diagonal-corner-A-corner-B`, `distance-<punto_a>-<punto_b>`. `m_real` se asocia
por `measurement_id`; las mediciones aproximadas y sin escala se conservan
etiquetadas, y el error solo se calcula con unidad `m`.

El visor web registra una medida real mediante
`POST /scans/{scan_id}/measurements/reference` con `measurement_id` y
`m_real` en metros. La ruta exige autorización de edición y devuelve
`201` con el mismo formato que `GET /measurements`, incluido el error
calculado. El backend regenera `result.json` en segundo plano con el flujo
de publicación existente. CORS permite el POST en esta ruta desde los
orígenes configurados del visor.

## Hoja imprimible de la referencia

`GET /calibration-board/sheet.pdf?marker_side_m=0.10&paper=letter` devuelve un PDF
(`application/pdf`, `Content-Disposition: inline`) con un marcador ArUco por página
(board `scanit-v1`, `DICT_4X4_50`, IDs 0 y 1). El cuadrado negro exterior mide
`marker_side_m` al imprimir al 100 %; cada página lleva marcas de centro y una regla de
control de 10 cm. Parámetros opcionales: `marker_side_m` (metros, por defecto
`sheet_default_marker_side_m`) y `paper` (`letter` o `a4`, por defecto
`sheet_default_paper`). No depende de ningún escaneo: la definición de la board es
reutilizable, la escala no.

Errores `400`: `MARKER_SIDE_OUT_OF_RANGE` (fuera de `min_marker_side_m`…`max_marker_side_m`),
`MARKER_TOO_LARGE_FOR_PAPER` (`details.max_marker_side_m`) e `INVALID_REQUEST`
(parámetros mal formados o papel no admitido). La piden la app iOS (pantalla de
referencia métrica, menú Compartir/Imprimir) y el visor web (panel "Hoja de marcadores
ArUco"); también se genera en el PC con `python -m scanit.aruco_sheet`.

## Comprobación de conexión

`GET /health` responde `200` con `{"status": "ok", "service": "scanit-api", "version": "..."}`
tras consultar la base de datos; si esta no responde, `500 INTERNAL_ERROR`. La app lo usa
en "Probar conexión" y exige `service == "scanit-api"` para distinguir el backend de otro
servicio que escuche en esa IP y puerto.

## Retirar un modelo de Cloudflare

`POST /scans` admite `deletion_public_key`, una clave pública Ed25519 de
32 bytes en Base64. La API la registra al crear el escaneo y no la devuelve
en las respuestas. Los escaneos anteriores mantienen acceso de lectura.

`DELETE /scans/{scan_id}/publication` requiere `request_id` (UUID),
`issued_at` (segundos Unix) y `signature` (Base64). Se firma en UTF-8
`scanit-delete-r2-v1\n{scan_id}\n{request_id}\n{issued_at}`. El servidor
comprueba la clave del escaneo, la vigencia y el uso único del identificador.
El PIN opcional se comprueba en el iPhone antes de firmar.

Devuelve `200` con `publication_status: "NOT_PUBLISHED"`. Solo se borran
`model.glb` y `result.json` en R2. El procesamiento, la escala y la captura
local se conservan. Si el borrado es parcial, se bloquean nuevas URLs de
lectura mientras el iPhone de origen puede reintentar con otra firma.
