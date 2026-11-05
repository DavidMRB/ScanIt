# Contrato del paquete de captura

Cada escaneo se almacena como un directorio con un `manifest.json` y los
archivos de imagen aceptados:

```text
scan_id/
  manifest.json
  frames/
    frame-000001.jpg
```

El manifiesto debe incluir `schema_version`, `scan_id`, `device_model`,
`ios_version`, `capture_method`, `frames` y `metric_reference`.

Cada frame debe registrar:

```json
{
  "frame_id": "frame-000001",
  "file": "frames/frame-000001.jpg",
  "timestamp": 0.0,
  "camera_transform": {
    "rows": 4,
    "columns": 4,
    "values": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    "convention": "arkit-camera-to-world"
  },
  "intrinsics": {
    "rows": 3,
    "columns": 3,
    "values": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    "convention": "pixel"
  },
  "image_width": 1920,
  "image_height": 1440,
  "tracking_state": "normal",
  "orientation": "landscape_right"
}
```

`camera_transform` es la transformación cámara-a-mundo de ARKit. El pipeline
debe convertirla explícitamente al sistema `scanit-right-handed-y-up` antes de
generar el resultado. Las dimensiones reales de la imagen se leen del buffer
capturado y no se asumen por modelo de teléfono.

`zone` (opcional, máx. 32 caracteres) indica la etapa o zona de captura con la
que la app seleccionó el frame: `reference` (etapa de marcadores ArUco, solo con
"Usar referencia"), `wall_N` (sector de orientación N, de `yaw_sector_count`
porciones iguales de 360°; **no** es una pared detectada), `floor` o `ceiling`.
Es informativo: el backend no lo usa para reconstruir ni para escalar.

El backend debe rechazar frames duplicados, manifiestos incompletos y
referencias a archivos inexistentes.
