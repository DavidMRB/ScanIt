# Task 008 — Integrar COLMAP

## Specs
- 05-3d-reconstruction.md
- 04-backend-processing.md

## Tipo
**MVP / pipeline principal sin LiDAR**

## Objetivo

Reconstruir el espacio a partir de los frames capturados por ScanIt, separando SfM de MVS y respetando las limitaciones de la RTX 3050 de 4 GB.

## Implementar

### Etapa 1 — SfM

- workspace por scan;
- ingestión de imágenes;
- feature extraction;
- matching;
- mapper/SfM;
- exportación de poses;
- logs;
- validación de imágenes registradas.

### Etapa 2 — MVS

- undistortion;
- PatchMatch stereo;
- stereo fusion;
- dense point cloud;
- parámetros configurables para VRAM.

## Parámetros de memoria

El worker debe poder reducir:

- `max_image_size`;
- número de imágenes fuente;
- configuración de consistencia geométrica;
- uso de GPU.

La configuración inicial debe ser conservadora para 4 GB de VRAM.

## Criterios

- Un dataset de prueba produce una reconstrucción SfM válida.
- Las imágenes no registradas quedan identificadas.
- MVS puede ejecutarse con el perfil configurado o falla explícitamente por recursos.
- Los errores quedan registrados.
- El resultado puede pasar a Open3D.

## Implementación

`backend/scanit/colmap.py` (SfM y MVS separables), `pipeline_error.py`,
`worker.py` (`colmap_pipeline`), umbrales en `config.py`.

- Workspace por job: `data/scans/<scan_id>/jobs/<job_id>/colmap/` con
  `database.db`, `sparse/`, `dense/`, `logs/<etapa>.log`, `poses.json` y
  `colmap_result.json`. Cada etapa guarda su salida completa; si falla, el
  `error_code` es `COLMAP_<ETAPA>_FAILED` o `_TIMEOUT` y el job registra el final
  del log.
- SfM: `feature_extractor` con cámara PINHOLE única inicializada con los
  intrínsecos de ARKit, matcher `exhaustive` (o `sequential`), `mapper`. Si hay
  varios modelos se elige el de más imágenes. Las imágenes no registradas se
  identifican (log, `colmap_result.json`) y se exige un mínimo
  (`min_registered_images=10`, `min_registered_ratio=0.6`) o el job falla con
  `SFM_TOO_FEW_REGISTERED_IMAGES`.
- Poses exportadas: mundo-a-cámara COLMAP (ejes OpenCV, cuaternión wxyz),
  escala **arbitraria**; la conversión a `scanit-right-handed-y-up` y la escala
  son de las Tasks 006c/009.
- MVS: `image_undistorter` → `patch_match_stereo` → `stereo_fusion` →
  `dense/fused.ply`. Perfil conservador: `mvs_max_image_size=1000`,
  `mvs_max_num_src_images=8` (se escribe en `patch-match.cfg`), consistencia
  geométrica activada. Ante falta de memoria de GPU reduce `max_image_size` a la
  mitad (mínimo 400, `mvs_oom_retries=2`) y, si no basta, falla con
  `MVS_OUT_OF_GPU_MEMORY`. Sin CUDA falla con `MVS_CUDA_UNAVAILABLE`.
- Parámetros por job en `POST /process` (validados, 400 `INVALID_JOB_PARAMETERS`):
  `sfm_max_image_size`, `sfm_matcher`, `use_gpu`, `gpu_index`, `run_mvs`,
  `mvs_max_image_size`, `mvs_max_num_src_images`, `mvs_geom_consistency`.
- Tras reconstruir, el job termina en `FAILED` con `PIPELINE_NOT_IMPLEMENTED`
  hasta que existan 006c/009/010/011; los artefactos de COLMAP quedan en disco.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 51 tests (~35 s)
```

Verificado (WSL, COLMAP 3.12.6 **sin CUDA**): 51 tests. SfM real sobre una
habitación sintética texturizada de 24 vistas: 24/24 registradas, 2 816 puntos,
error de reproyección medio 0,23 px; tras alinear con una similitud, las
posiciones de cámara coinciden con la verdad a 1,7 mm (escala COLMAP 0,158,
confirmando que no es métrica). Fallo por pocas imágenes registradas, tamaños
inconsistentes, binario ausente y `MVS_CUDA_UNAVAILABLE` probados con la build
real; MVS (éxito, reducción por OOM, OOM agotado, fallo de comando, timeout,
nube vacía) probado con un `colmap` simulado. Flujo API → worker → COLMAP
probado de extremo a extremo.

**No verificado:** MVS real. La build instalada es "without CUDA" y
`patch_match_stereo` solo existe con CUDA, así que no se ejecutó PatchMatch, no
se midió el uso de VRAM ni se validaron los nombres de opciones
`--PatchMatchStereo.*` contra una build con CUDA. Tampoco se probó con capturas
reales del iPhone (la habitación sintética es mucho más fácil que una real).
Para desbloquear MVS hace falta instalar COLMAP con CUDA en WSL2 (ver
`docs/development-environment.md`) y repetir con un dataset real.
