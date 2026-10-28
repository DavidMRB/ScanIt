# Entorno de desarrollo

El código del proyecto vive en WSL2, bajo el repositorio actual. Ejecutar
Python, FastAPI, COLMAP, Open3D y el tooling de Three.js desde WSL, no desde
`/mnt/c`, para evitar problemas de rendimiento, permisos y rutas.

El iPhone debe alcanzar la IP de Windows/WSL configurada para el backend. No
asumir que `localhost` de WSL es accesible desde el dispositivo. La dirección,
el puerto, ATS y el permiso de red local deben configurarse solo para
desarrollo y documentarse cuando se verifique el entorno.

Comprobaciones requeridas:

```bash
nvidia-smi
python --version
colmap -h
```

Las credenciales de Cloudflare R2 se suministran mediante variables de entorno
(`SCANIT_R2_*`), nunca en un archivo del repositorio.

## Estado verificado

Verificado en WSL2 Ubuntu 26.04:

- Python 3.14.4;
- `pip` 26.2.2 dentro de `backend/.venv`;
- FastAPI 0.159.1;
- OpenCV contrib 5.0.0.93 con `cv2.aruco`;
- Open3D 0.20.0;
- COLMAP 3.12.6;
- `nvidia-smi` ve una NVIDIA RTX 3050 Laptop GPU con 4096 MiB.

La build de COLMAP instalada desde Ubuntu se identifica como `without CUDA`.
Por tanto, la GPU es visible para WSL2, pero esta instalación de COLMAP no
puede utilizarla para MVS. El MVP debe poder ejecutar COLMAP en CPU o instalar
posteriormente una build con CUDA verificada.

`xtool` 1.22.2 está instalado y el Darwin SDK de xtool está presente. La
compilación de `ScanIt/` todavía falla porque el entorno no expone un compilador
Swift cuya versión pueda obtener xtool. La compilación y la instalación en
iPhone requieren resolver ese toolchain y probarlas en el dispositivo.

## Backend para el iPhone (Task 006d)

El iPhone usa HTTP contra el backend en la red local de desarrollo. El backend
nunca se expone a Internet.

```bash
cd backend && source .venv/bin/activate
uvicorn scanit.app:create_app --factory --host 0.0.0.0 --port 8000
python -m scanit.worker
```

`ScanIt/Info.plist` define `SCANIT_API_BASE_URL` (vacía por defecto: la app
muestra un error explícito). Debe ser `http://<IP de Windows en la LAN>:8000`;
`localhost` de WSL2 no es alcanzable desde el dispositivo, y puede hacer falta
reenviar el puerto de Windows a WSL2 y abrir el firewall. La app declara
`NSAllowsLocalNetworking` (HTTP solo hacia la red local) y
`NSLocalNetworkUsageDescription`. Sin verificar en el dispositivo.

## Cloudflare R2 (Tasks 012/012b)

La publicación es opcional y se activa solo con variables de entorno; sin ellas el
backend funciona igual y los escaneos quedan `NOT_PUBLISHED`. Con configuración
parcial, el arranque falla con `R2_CONFIG_INCOMPLETE`.

| Variable | Contenido |
|---|---|
| `SCANIT_R2_BUCKET` | Bucket **privado** |
| `SCANIT_R2_ENDPOINT` | `https://<account_id>.r2.cloudflarestorage.com` |
| `SCANIT_R2_ACCESS_KEY_ID`, `SCANIT_R2_SECRET_ACCESS_KEY` | Token de API de R2 |
| `SCANIT_VIEWER_ORIGINS` | Orígenes del visor web para CORS, separados por comas |
| `SCANIT_PRESIGNED_URL_TTL_SECONDS` | Opcional (900 por defecto) |

Nunca guardes las claves en el repositorio, en la app iOS ni en el visor. Mantén el
acceso público del bucket desactivado. Pasos y comprobaciones pendientes con
Cloudflare real en `docs/tasks/012b-r2-migration.md`. Sin verificar contra R2 real.

## Visor web (Task 013)

El visor vive en `web/` (Vite, Three.js, Vitest, Playwright) y necesita **Node ≥ 22.22**.
En WSL2 sin `sudo` se instaló Node en `~/.local/node` desde el tarball oficial
(`https://nodejs.org/dist/latest-v22.x/`) y se añadió `~/.local/node/bin` al `PATH`.

```bash
cd web && npm install
npm test                    # unitarias e integración (jsdom, sin WebGL)
npx playwright install chromium && npm run test:e2e    # Chromium real con WebGL
```

Chromium en WSL2 necesita librerías del sistema (`libnss3`, `libnspr4`, `libasound2`).
Con `sudo`: `sudo npx playwright install-deps chromium`. Sin `sudo` se extrajeron con
`apt-get download` + `dpkg -x` a `~/.local/chromelibs` y se exportó `LD_LIBRARY_PATH`
al ejecutar los E2E. El backend para el visor y su configuración están en `web/README.md`.

## Visor en la app iOS (Task 014)

`scripts/build-viewer.sh` (Node >= 22.22) construye `web/` y copia el resultado a
`ScanIt/Sources/ScanIt/Resources/Viewer/`, que `Package.swift` declara como recurso; hay que
ejecutarlo antes de `xtool dev build`. Para que el visor de la app pueda consultar el backend y R2,
añade `scanit-viewer://app` a `SCANIT_VIEWER_ORIGINS` (y aplica `python -m scanit.publication cors`).
Sin verificar en iPhone.

## Backend para el iPhone y escaneo real (Task 016)

`SCANIT_HOST=0.0.0.0 scripts/run-backend.sh` arranca la API y el worker (procesos separados). Por defecto
escucha solo en `127.0.0.1`; abrirlo a la red local es una decisión explícita y nunca a Internet (no hay
autenticación). El runbook completo del escaneo real está en `docs/tasks/016-integration.md`.
