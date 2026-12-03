# Almacenamiento de artefactos (Cloudflare R2) y `result.json`

El MVP solo publica los artefactos finales en un bucket **privado** de Cloudflare R2
(API S3-compatible):

```text
scans/{scan_id}/model.glb
scans/{scan_id}/result.json
```

El backend usa claves de acceso de R2 mediante variables de entorno (`SCANIT_R2_*`).
Nunca se incluyen en el repositorio, en la app ni en el visor.

`result.json` debe incluir:

```json
{
  "schema_version": "1.0",
  "scan_id": "scan-123",
  "created_at": "2026-10-22T14:00:00+00:00",
  "capture_method": "photogrammetry",
  "scale_source": "aruco_scan",
  "calibration_status": "VALIDATED",
  "processing_status": "COMPLETED",
  "publication_status": "PUBLISHED",
  "warnings": [],
  "metric_status": "validated",
  "spatial_result": {},
  "measurements": [],
  "model": {"format": "glb", "storage_key": "scans/scan-123/model.glb",
            "mode": "structure", "layers": ["structure"]}
}
```

`model.mode` es el modo pedido (`structure`, `detail` o `both`, parámetro de job `model_mode`) y
`model.layers` las capas del GLB: cada capa es un nodo con ese nombre. `structure` es la habitación
cerrada (suelo, techo y paredes de `spatial_result`; material de una sola cara: se ve desde dentro) y
`detail` la malla densa. Con `both` el visor muestra primero la estructura. `asset.extras` del GLB repite
`model_mode`, `layers` y `default_layer`. Un resultado anterior sin `mode` ni `layers` equivale a un
único nodo con la malla.

La capa `structure` puede integrar una imagen JPEG con fotografías proyectadas.
El GLB usa `TEXCOORD_0` para la proyección y `_FLAT_COLOR` para conservar los
colores originales en el visor compartido. Cuando hay fotos, el GLB señala la
fracción de cobertura de cada superficie en `asset.extras.structure_photo_coverage`.
El visor muestra las fotos por defecto y permite alternarlas con colores planos.

Los campos usan `snake_case`. `calibration_status` y `processing_status`
describen estados del backend; `publication_status` describe la subida final.
Los estados de la interfaz iOS no se mezclan con estos campos.

`created_at` es la fecha UTC original del escaneo registrada por el backend.
`GET /scans/{scan_id}/models` también la devuelve para abrir modelos anteriores.
Las publicaciones nuevas guardan esa fecha como metadato personalizado de R2
`created-at` en ambos artefactos. La fecha de modificación de R2 corresponde a la subida.

`GET /scans/{scan_id}/models` incluye `finish_design` con `revision` y
`surfaces`. La revisión 0 representa la ausencia de un diseño guardado. El
visor envía `job_id`, `revision` y `surfaces` en `PUT /scans/{scan_id}/finishes`.
Cada superficie usa un identificador de `spatial_result`, un color hexadecimal
o vacío y una textura del catálogo o vacía. Un mapa vacío restaura todos los
acabados originales al guardar. El backend devuelve el diseño con su revisión
nueva, o `409 FINISH_DESIGN_CONFLICT` si cambió el job o la revisión. El diseño
vive en SQLite. Exportar genera una copia GLB en el visor para descargar.

`metric_status` se deriva así:

| `scale_source` | `calibration_status` | `metric_status` |
|---|---|---|
| `aruco_scan` | `VALIDATED` | `validated` |
| `aruco_scan` | `REFERENCE_DETECTED` | `approximate` |
| `arkit_estimated` | `UNCALIBRATED` | `approximate` |
| `unscaled` | `UNCALIBRATED` o `PENDING_REFERENCE` | `unscaled` |
| cualquier fuente | `INVALID` | `unscaled` |

El bucket es privado y debe permitir `GET`/`HEAD` desde el origen del visor web
mediante CORS. La escritura solo la realiza el backend. `result.json` **nunca** contiene
URLs prefirmadas (caducan): identifica los objetos por `storage_key`.

## Campos adicionales y publicación (Task 011)

`result.json` incluye además `job_id`, `generated_at`, `scale`
(`scale_factor`, `unit`, `board_id`, motivos), `provenance`, `dimensions` y
`quality`. `publication_status` refleja el estado real: el backend lo escribe
como `NOT_PUBLISHED` al generar el resultado y la publicación en R2 (Tasks 012/012b) lo
actualiza. Cada elemento de `warnings` lleva `code`, `message` y `source`
(`scale` o `geometry`).

Con escala aplicada `spatial_result.coordinate_system.unit` es `"m"`; sin ella,
`"arbitrary_unit"` (ver `spatial-result.md`). El GLB conserva el mismo estado en
`asset.extras`. Si el usuario continuó tras una comprobación previa
insuficiente, el estado nunca es `validated` y `warnings` incluye
`PRECHECK_INSUFFICIENT`.

## Artefactos y URLs prefirmadas (Tasks 012/012b)

`GET /scans/{scan_id}/models` es el contrato con el visor y la app. Cada artefacto:

| Campo | Significado |
|---|---|
| `name`, `kind`, `content_type` | `model.glb` (`model`, `model/gltf-binary`) o `result.json` (`result`, `application/json`) |
| `storage_key` | Clave del objeto en el bucket: `scans/{scan_id}/model.glb` o `.../result.json` |
| `local_path`, `size_bytes`, `sha256` | Copia local y su tamaño y hash actuales |
| `url`, `url_expires_at` | **Solo si `publication_status = PUBLISHED`**: URL prefirmada de solo lectura generada en esa petición y su caducidad |

Las URLs prefirmadas (SigV4, solo `GET`) caducan (`SCANIT_PRESIGNED_URL_TTL_SECONDS`,
900 s por defecto, máximo 7 días); no se guardan en `result.json`, en la base de datos
ni en los logs. El visor obtiene `storage_key` y una URL fresca llamando a este
endpoint y repite la llamada cuando caduque. Si el escaneo está `PUBLISHED` pero el
backend no tiene R2 configurado, responde `503 STORAGE_NOT_CONFIGURED`. Si la
publicación falló, `publication_status = "FAILED"`, no hay `url` y
`publication_error` (`error_code`, `message`) describe el motivo. Las URLs dan acceso a
interiores de viviendas: no se registran ni se comparten.

### Consumo por el visor web (Task 013)

El visor llama a `GET /scans/{scan_id}/models` desde el navegador, es decir, desde
otro origen: el backend permite `GET` desde los orígenes de
`SCANIT_VIEWER_ORIGINS`, nunca `*` ni credenciales. En `PUT /scans/{scan_id}/finishes`
permite a esos mismos orígenes guardar el diseño. Con `GET /models`, el visor descarga
cada artefacto con su `url` (sin cookies), comprueba `size_bytes` y `sha256`, y si la
descarga falla por caducidad (401/403) vuelve a llamar a `GET /models` para obtener URLs
nuevas y reintenta una vez. El bucket debe tener también CORS (`GET`/`HEAD`) para el
origen del visor.

### Navegación y mediciones en el visor (Task 015)

El visor usa del `result.json` ya descargado con la URL prefirmada: `spatial_result.bounds`,
`spatial_result.surfaces` (el suelo, `kind = "floor"`, limita el recorrido),
`spatial_result.measurement_points` (esquinas a las que se imanta la medición) y `measurements`
(`value`, `unit`, `metric_status`, `points`, `m_real`, `absolute_error_m`, `relative_error_percent`,
`error_status`, `warnings`). `GET /models` proporciona los enlaces a los artefactos.
Si se registra una medida real desde el visor web, `POST /scans/{scan_id}/measurements/reference`
devuelve el error actualizado. El backend recalcula y publica `result.json`.
