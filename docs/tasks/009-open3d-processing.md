# Task 009 — Procesar geometría con Open3D

## Specs
- 05-3d-reconstruction.md
- 06-measurement-and-error.md
- 07-3d-models.md

## Tipo
**MVP / pipeline principal sin LiDAR**

## Objetivo

Procesar la geometría generada por COLMAP para medición y modelos, incluyendo orientación, planos y dimensiones.

## Implementar

- carga;
- limpieza;
- filtrado;
- transformación de coordenadas;
- normalización de unidades;
- aplicación de escala;
- estimación de normales;
- detección de planos;
- identificación de suelo/techo cuando sea posible;
- agrupación de planos de pared;
- detección de intersecciones/esquinas;
- generación/procesamiento de malla;
- exportación intermedia.

## Criterios

- La geometría puede visualizarse.
- La escala aplicada queda registrada.
- El sistema conserva el sistema de coordenadas.
- Las superficies dominantes pueden identificarse en datasets adecuados.
- El resultado puede alimentar la capa de mediciones.

## Implementación

`backend/scanit/geometry.py` (`process_geometry`, `load_cloud`), umbrales en
`config.py` (bloque "Geometría con Open3D") y `geometry_stage` en `worker.py`
(estado de job `SCALING`, etapa `geometry`, tras `scale_stage`).

- Entrada: `dense/fused.ply` si existe y es suficiente; si no, la nube dispersa
  del SfM con advertencia `DENSE_CLOUD_NOT_AVAILABLE` (la build local no tiene
  CUDA, así que hoy siempre se usa la dispersa).
- Conversión de ejes (documentada en el módulo): `ARKit → scanit` es la
  identidad; `COLMAP → ARKit` se obtiene promediando por frame
  `G_i = M_i · diag(1,-1,-1) · R_w2c,i` (SVD). La dispersión de `G_i` mide la
  coherencia de la gravedad; por encima de `gravity_max_mean_spread_deg` el job
  falla con `GRAVITY_INCONSISTENT`. Punto scanit = `scale_factor · G · p + offset`.
- Escala: se aplica el `scale_factor` de 006c. Sin escala la geometría queda en
  unidades arbitrarias y `coordinate_system.unit` es `"arbitrary_unit"` (en vez de
  `"m"`) con advertencia `UNSCALED_GEOMETRY`. Esto se aparta del contrato, que
  solo prevé `"m"`: se prefirió no etiquetar como metros unidades que no lo son.
- Limpieza: filtro estadístico de atípicos + voxel; recorte a la envolvente de
  las superficies (con ≥ 3 paredes). Todos los umbrales son relativos a la
  diagonal robusta de la nube, así que valen con o sin escala.
- Planos: RANSAC iterativo (semilla fija), reajuste por mínimos cuadrados,
  fusión de planos casi coincidentes, clasificación suelo / techo / pared según
  la gravedad (normales ajustadas a vertical u horizontal). Planos inclinados se
  ignoran con advertencia. Sin suelo o techo detectado se avisa
  (`NO_FLOOR_DETECTED`, `NO_CEILING_DETECTED`); no se inventan.
- Paredes: normal hacia la cámara más cercana (válido en habitaciones cóncavas),
  quad de suelo a techo acotado por la extensión observada; agrupación por
  orientación (`dimensions.wall_groups`).
- Esquinas: intersección de paredes no paralelas que se tocan →
  `measurement_points` (`corner-N-floor/ceiling`); `segments`: `wall_base`
  (entre esquinas, o `observed_extent` si la pared tiene < 2 esquinas) y
  `vertical_edge`. Los campos de `segments` y `measurement_points` son una
  definición propia de esta task (el contrato solo muestra las listas vacías);
  la Task 010 los consume.
- Dimensiones (`geometry.json › dimensions`): altura de la habitación y largo de
  cada pared; no se fuerza un único largo y ancho.
- Malla: Poisson (profundidad 8) con normales orientadas a la cámara más
  cercana y recorte de baja densidad; falla con `MESH_GENERATION_FAILED`.
- Origen: suelo en `y = 0`, mínimo de x y z en 0.
- Salida: `jobs/<job_id>/geometry/{cloud.ply, mesh.ply, geometry.json}`. El GLB y
  `result.json` son de la Task 011.
- Límites conocidos: suelo y techo son la envolvente convexa de sus puntos
  (en una habitación en L el suelo observado es convexo); la nube dispersa da
  mallas pobres.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 70 tests (~60 s)
```

Verificado: 70 tests, 8 nuevos en `tests/test_geometry.py` con habitaciones
sintéticas (giradas, inclinadas, con ruido, atípicos y una similitud COLMAP
desconocida): rectangular (4 × 5 × 2,5 m recuperados a ≤ 2 %, suelo en y = 0,
normales y devanado coherentes, malla), en L con 6 paredes y 6 esquinas, sin
escala, sin techo, y errores explícitos (`POINT_CLOUD_TOO_SMALL`,
`GRAVITY_NOT_ESTIMABLE`, `GRAVITY_INCONSISTENT`). Además, flujo API → worker →
COLMAP real → escala → geometría: 4 paredes con proporción 5:4 y dispersión de
gravedad de 0,06° sobre el SfM de la habitación sintética (sin suelo ni techo
porque las cámaras miran hacia fuera).

No verificado: nube densa de MVS (sin CUDA), escaneos reales del iPhone (la
calidad de los planos con paredes lisas o mobiliario), el ajuste de los umbrales
y la deriva de ARKit sobre la estimación de gravedad en recorridos largos.
