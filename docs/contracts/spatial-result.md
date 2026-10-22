# Contrato `SpatialResult`

## Propósito

Representar el resultado geométrico producido por fotogrametría.

## Convenciones

- JSON en `snake_case`.
- Distancias en metros.
- Sistema de coordenadas derecho, con `x` a la derecha, `y` hacia arriba y
  `z` hacia el observador. El avance de la cámara se representa como `-z`.
- Esta convención es la convención única del resultado. Las conversiones desde
  ARKit, COLMAP, OpenCV y Open3D deben producirla antes de exportar a glTF.
- El origen, la orientación y la conversión aplicada deben quedar registrados
  en `coordinate_system`.

```json
{
  "schema_version": "1.0",
  "coordinate_system": {
    "name": "scanit-right-handed-y-up",
    "unit": "m",
    "origin": "reconstruction_origin",
    "source_conversion": "arkit_colmap_opencv_open3d_to_scanit"
  },
  "surfaces": [
    {
      "id": "wall-1",
      "kind": "wall",
      "vertices": [[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [3.0, 2.5, 0.0], [0.0, 2.5, 0.0]],
      "normal": [0.0, 0.0, 1.0]
    }
  ],
  "segments": [],
  "measurement_points": [],
  "bounds": {
    "min": [0.0, 0.0, 0.0],
    "max": [3.0, 2.5, 4.0]
  }
}
```

Los vértices de una superficie completa y los puntos de medición deben
conservarse en el mismo sistema de coordenadas. Una habitación no rectangular
se representa mediante varias paredes o segmentos; nunca se fuerza un único
`length` y `width`.

`spatial_result` contiene únicamente geometría. El método, la escala, los
estados, las advertencias y las mediciones pertenecen al nivel superior de
`result.json`.
