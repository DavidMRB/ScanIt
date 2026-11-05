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

## Backend para el iPhone (red local)

El iPhone usa HTTP contra el backend en la red local de desarrollo. El backend
nunca se expone a Internet ni a redes públicas: no tiene autenticación.

Para que el iPhone llegue al backend tienen que cumplirse **cuatro condiciones**
(verificado el 2026-10-29: fallaban las cuatro y ningún escaneo llegó al backend):

1. **Misma red local.** El iPhone y el PC deben estar detrás del mismo router. Da
   igual que el iPhone use el Wi‑Fi de 2,4 o 5 GHz y el PC Ethernet o Wi‑Fi: el
   router los une en la misma red. No funciona con datos móviles, con la red de
   invitados ni con "aislamiento de clientes/AP isolation". Comprobación: en el
   iPhone, Ajustes → Wi‑Fi → (i), la IP debe ser de la misma subred que la del PC
   (p. ej. `192.168.1.x`) y el mismo router.
2. **IP correcta en la app.** La dirección del backend debe ser
   `http://<IP del adaptador del PC que está conectado>:8000`. Se cambia desde la pantalla
   de inicio de la app ("Servidor (backend)" → "Probar conexión" → "Guardar"; se guarda en
   el iPhone y no hace falta recompilar). El valor inicial es `SCANIT_API_BASE_URL` de
   `ScanIt/Info.plist`; "Restaurar" vuelve a él. Ethernet y Wi‑Fi
   tienen IPs distintas (en este PC: Ethernet `192.168.1.15`, Wi‑Fi `192.168.1.5`).
   Conviene reservar la IP en el router. `localhost` nunca sirve desde el iPhone.
3. **Backend escuchando en la red.** `scripts/run-backend.sh` escucha por defecto
   solo en `127.0.0.1`. Para el iPhone: `SCANIT_HOST=0.0.0.0 scripts/run-backend.sh`.
4. **WSL2 y firewall.** En el modo de red por defecto de WSL2 (NAT) el puerto de WSL
   no es visible desde la LAN, y en redes "Públicas" Windows bloquea las conexiones
   entrantes. `scripts/windows/expose-backend-lan.ps1` (PowerShell **como
   Administrador**) activa `networkingMode=mirrored` en `%USERPROFILE%\.wslconfig`
   y crea reglas de entrada solo para TCP 8000, solo en redes Privadas (Firewall de
   Windows y firewall de Hyper-V para WSL). Con `-SetPrivate` cambia a Privada la red
   conectada; `-Remove` lo deshace.

```powershell
# PowerShell como Administrador
powershell -ExecutionPolicy Bypass -File \wsl.localhost\Ubuntu\home\david\ScanIt\scripts\windows\expose-backend-lan.ps1 -SetPrivate
wsl --shutdown    # aplica el modo mirrored; vuelve a abrir WSL
```

```bash
SCANIT_HOST=0.0.0.0 scripts/run-backend.sh      # API + worker
```

Prueba: con el backend arrancado, abrir en Safari del iPhone
`http://<IP del PC>:8000/docs`. Si carga la documentación de FastAPI, la app también
puede subir. Si no carga, revisar en este orden: red del iPhone (1), IP (2),
`ss -ltnp | grep 8000` en WSL debe mostrar `0.0.0.0:8000` (3), perfil de red Privado y
reglas (4). La primera vez, iOS pide permiso de **red local** para ScanIt; si se denegó,
actívalo en Ajustes → Privacidad y seguridad → Red local. La app declara
`NSAllowsLocalNetworking` (HTTP solo hacia la red local) y `NSLocalNetworkUsageDescription`.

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

### MVS de COLMAP sin CUDA

La build de COLMAP instalada es "without CUDA" y el MVS falla con `MVS_CUDA_UNAVAILABLE`.
`SCANIT_MVS_ENABLED=false scripts/run-backend.sh` omite el MVS (por defecto es `true`; solo se
admite `true`/`false`/`1`/`0`, otro valor impide arrancar). El job termina con la nube dispersa del SfM
y la geometría añade la advertencia `DENSE_CLOUD_NOT_AVAILABLE`. La calidad de la geometría con la nube
dispersa no está evaluada.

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
