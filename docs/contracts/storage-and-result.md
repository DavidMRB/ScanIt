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
