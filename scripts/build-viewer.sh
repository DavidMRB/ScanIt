#!/usr/bin/env bash
# Construye el visor web (web/) y lo copia a los recursos de la app iOS (Task 014).
# Requiere Node >= 22.22 (ver docs/development-environment.md).
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="$repo/ScanIt/Sources/ScanIt/Resources/Viewer"

cd "$repo/web"
npm ci --no-audit --no-fund
# Sin VITE_SCANIT_API_BASE_URL: dentro de la app, el backend lo inyecta el código nativo.
env -u VITE_SCANIT_API_BASE_URL npm run build

# Conserva el README de la carpeta y sustituye el resto.
find "$dest" -mindepth 1 ! -name README.txt -delete
cp -R dist/. "$dest/"
cp native/csp.txt "$dest/csp.txt"
echo "Visor copiado a $dest"
