#!/usr/bin/env bash
# Ejecuta COLMAP (con CUDA) dentro de un contenedor Docker, como si fuera un binario local.
# El backend lo usa con SCANIT_COLMAP_BINARY (ver scripts/run-backend.sh y GUIA-EJECUCION.md):
#
#   SCANIT_COLMAP_BINARY="$PWD/scripts/colmap-docker.sh" scripts/run-backend.sh
#
# Requisitos: Docker Desktop con la integración de WSL activada y acceso a la GPU.
# El directorio de datos se monta en la MISMA ruta dentro del contenedor, porque el backend
# pasa rutas absolutas a COLMAP. Solo se monta ese directorio (nada más del PC).
#
# Variables: SCANIT_DATA_DIR (por defecto backend/data), SCANIT_COLMAP_IMAGE
# (por defecto colmap/colmap:latest).
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
data_dir="$(realpath -m "${SCANIT_DATA_DIR:-$repo/backend/data}")"
image="${SCANIT_COLMAP_IMAGE:-colmap/colmap:latest}"
mkdir -p "$data_dir"

# --user: los archivos creados por COLMAP quedan a nombre de tu usuario, no de root.
exec docker run --rm --gpus all \
  --user "$(id -u):$(id -g)" \
  -v "$data_dir:$data_dir" \
  -w "$data_dir" \
  "$image" colmap "$@"
