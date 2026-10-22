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
