# Firebase Storage y `result.json`

El MVP solo publica los artefactos finales:

```text
scans/{scan_id}/model.glb
scans/{scan_id}/result.json
```

El backend usa una cuenta de servicio mediante variables de entorno. Nunca se
incluye la cuenta en el repositorio ni en la app.

`result.json` debe incluir:

```json
{
  "schema_version": "1.0",
  "scan_id": "scan-123",
  "capture_method": "photogrammetry",
  "scale_source": "aruco_scan",
  "calibration_status": "VALIDATED",
  "processing_status": "COMPLETED",
  "publication_status": "PUBLISHED",
  "warnings": [],
  "metric_status": "validated",
  "spatial_result": {},
  "measurements": [],
  "model": {"format": "glb", "path": "scans/scan-123/model.glb"}
}
```

Los campos usan `snake_case`. `calibration_status` y `processing_status`
describen estados del backend; `publication_status` describe la subida final.
Los estados de la interfaz iOS no se mezclan con estos campos.

`metric_status` se deriva así:

| `scale_source` | `calibration_status` | `metric_status` |
|---|---|---|
| `aruco_scan` | `VALIDATED` | `validated` |
| `aruco_scan` | `REFERENCE_DETECTED` | `approximate` |
| `arkit_estimated` | `UNCALIBRATED` | `approximate` |
| `unscaled` | `UNCALIBRATED` o `PENDING_REFERENCE` | `unscaled` |
| cualquier fuente | `INVALID` | `unscaled` |

El bucket debe permitir lectura desde el origen del visor web mediante CORS.
La escritura solo la realiza el backend.

## Campos adicionales y publicación (Task 011)

`result.json` incluye además `job_id`, `generated_at`, `scale`
(`scale_factor`, `unit`, `board_id`, motivos), `provenance`, `dimensions` y
`quality`. `publication_status` refleja el estado real: el backend lo escribe
como `NOT_PUBLISHED` al generar el resultado y la subida a Storage (Task 012) lo
actualiza. Cada elemento de `warnings` lleva `code`, `message` y `source`
(`scale` o `geometry`).

Con escala aplicada `spatial_result.coordinate_system.unit` es `"m"`; sin ella,
`"arbitrary_unit"` (ver `spatial-result.md`). El GLB conserva el mismo estado en
`asset.extras`. Si el usuario continuó tras una comprobación previa
insuficiente, el estado nunca es `validated` y `warnings` incluye
`PRECHECK_INSUFFICIENT`.

## Acceso y URLs (Task 012)

La lectura usa la URL de descarga de Firebase de cada archivo, con un token
aleatorio; las reglas de Storage deniegan el acceso directo por SDK y solo el
backend escribe. `result.json` publicado lleva `publication_status =
"PUBLISHED"` y `model.url` (enlace al GLB). El backend devuelve las URLs en
`GET /scans/{scan_id}/models` (`artifacts[].url`); si la publicación falla,
`publication_status = "FAILED"` y `publication_error` describe el motivo. Las URLs
dan acceso a interiores de viviendas: no se registran ni se comparten.
