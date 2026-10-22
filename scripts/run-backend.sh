#!/usr/bin/env bash
# Backend de desarrollo (API + worker) para probar con el iPhone (Task 016).
#
# Por defecto escucha solo en 127.0.0.1. Para que el iPhone lo alcance en la red local de
# desarrollo, indica la dirección de tu red (NUNCA lo expongas a Internet: no hay autenticación):
#
#   SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
#
# La configuración de R2 (SCANIT_R2_*) y de CORS (SCANIT_VIEWER_ORIGINS) se toma del entorno;
# ver docs/development-environment.md. Sin R2 los escaneos quedan NOT_PUBLISHED.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo/backend"
# shellcheck disable=SC1091
source .venv/bin/activate

host="${SCANIT_HOST:-127.0.0.1}"
port="${SCANIT_PORT:-8000}"
if [[ "$host" != "127.0.0.1" && "$host" != "localhost" ]]; then
  echo "AVISO: la API escucha en $host sin autenticación; úsala solo en tu red local de desarrollo." >&2
fi

# El worker es un proceso aparte: COLMAP no bloquea la API.
python -m scanit.worker &
worker=$!
trap 'kill "$worker" 2>/dev/null || true' EXIT INT TERM

uvicorn scanit.app:create_app --factory --host "$host" --port "$port"
