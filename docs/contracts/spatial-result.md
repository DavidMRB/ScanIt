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

En jobs que declaran `room_shape`, la transformación completa es
`p_scanit = scale_factor * H @ G @ p_colmap + translation`. `G` orienta según la
gravedad y `H` rota alrededor de Y para alinear la pared de referencia con +X.
`coordinate_system.plan_reference_wall_id` identifica la pared utilizada si
existe. El GLB usa las mismas posiciones que el resultado. En artefactos
anteriores, la vista de planta y las UV de acabados se alinean en el visor.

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

## Habitación cerrada e inferencias

El backend cierra la habitación (`scanit/shell.py`): las paredes detectadas se cortan en las
esquinas por intersección de planos y forman un único polígono cerrado, así que `floor-1` y
`ceiling-1` tienen la forma de ese polígono y comparten sus esquinas con las paredes. Lo que no se
observó se **infiere** y se marca:

- `surfaces[].inferred = true` (campo opcional; ausente significa observado) en una pared que no se
  detectó y se añadió para cerrar la habitación, en un suelo que no se detectó (su altura sale de la
  nube) o en un techo que no se detectó (su altura sale de la parte alta de la nube).
- `segments[].endpoints` de un `wall_base`: `"corners"` (ambas esquinas son intersecciones de paredes
  detectadas), `"observed_extent"` (solo la extensión observada, sin esquinas) o `"inferred"` (la pared
  o una vecina se infirió: la longitud depende de lo supuesto).

Las mediciones sobre superficies o extremos inferidos se publican con confianza baja y un motivo que
lo indica; nunca figuran como medidas observadas. Los avisos `WALLS_INFERRED`, `WALLS_MERGED`,
`WALLS_NOT_IN_SHELL`, `CEILING_INFERRED` y `SHELL_NOT_BUILT` (menos de `shell_min_walls` paredes
útiles: se conserva el comportamiento sin cerrar) acompañan al resultado. `geometry.quality.shell`
resume cuántas paredes se detectaron, infirieron o fusionaron.

Supuestos de la envolvente: un único polígono simple (sin columnas ni huecos interiores), paredes
verticales y lados faltantes perpendiculares a las paredes opuestas observadas. Los umbrales son
`shell_*` en `config.py` y no están calibrados con escaneos reales.

## Unidad según la escala

`coordinate_system.unit` depende de que exista una escala métrica:

- `"m"` solo cuando se aplicó un `scale_factor` obtenido de una referencia
  (`scale_source = aruco_scan`). Si la referencia solo superó parte de los
  criterios (`calibration_status = REFERENCE_DETECTED`), la unidad es `"m"`
  pero `metric_status` es `approximate`; solo `VALIDATED` da `validated`.
- `"arbitrary_unit"` cuando no hay escala aplicada (`unscaled`,
  `UNCALIBRATED`, `PENDING_REFERENCE` o `INVALID`). Las coordenadas son
  proporcionales a la realidad, pero no están en metros, y los consumidores no
  deben mostrarlas como tales.

La unidad describe las coordenadas; la fiabilidad la da `metric_status` en el
nivel superior de `result.json`. Nunca se escribe `"m"` sin una escala aplicada.

`spatial_result` contiene únicamente geometría. El método, la escala, los
estados, las advertencias y las mediciones pertenecen al nivel superior de
`result.json`.
