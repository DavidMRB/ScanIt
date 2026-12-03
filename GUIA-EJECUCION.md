# ScanIt — guía para poner todo a funcionar

Guía práctica del día a día: qué comandos ejecutar, **dónde** ejecutarlos y en qué orden.
Para el detalle técnico y las decisiones, ver `docs/development-environment.md`.

> El backend no tiene autenticación. Úsalo solo en tu red local (privada) y nunca lo
> expongas a Internet.

## 0. Dónde se ejecuta cada cosa

| Etiqueta | Dónde |
|---|---|
| **[PS-Admin]** | PowerShell de Windows abierto con "Ejecutar como administrador" |
| **[PS]** | PowerShell de Windows normal |
| **[WSL]** | Terminal de Ubuntu (WSL2). El proyecto está en `~/ScanIt` |
| **[iPhone]** | En el teléfono |

Resumen de procesos que deben estar corriendo para trabajar:

| Proceso | Terminal | Comando |
|---|---|---|
| Backend (API + worker) | [WSL] 1 | `SCANIT_HOST=0.0.0.0 scripts/run-backend.sh` |
| Front web (visor) | [WSL] 2 | `cd web && npm run dev` |

---

## 1. Configuración de red de WSL (modo `mirrored`)

**No hay que repetirla cada vez.** El modo `mirrored` queda guardado en
`%USERPROFILE%\.wslconfig` y las reglas de firewall quedan creadas. Para configuración
manual, integra el ajuste de `scripts/windows/.wslconfig.example` en tu configuración
existente. El ejemplo por sí solo no configura el firewall. Solo se hace:

- la primera vez;
- si cambias de red y la nueva está marcada como **Pública** (ver sección 5);
- si borraste `.wslconfig` o las reglas del firewall.

**[PS-Admin]**

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
cd \\wsl.localhost\Ubuntu\home\david\ScanIt\scripts\windows
.\expose-backend-lan.ps1 -SetPrivate
wsl --shutdown
```

- `Set-ExecutionPolicy ... -Scope Process` solo vale para esa ventana; hace falta porque
  el script está en una ruta de red (`\\wsl.localhost`) y Windows pide firma.
- `-SetPrivate` cambia a "Privada" las redes conectadas que estén como "Pública". Con red
  Pública la regla del firewall no se aplica y el iPhone no conecta.
- `wsl --shutdown` es obligatorio para que el modo `mirrored` se aplique. Cierra todas las
  ventanas de WSL.
- Después, abre una terminal WSL nueva.
- Si el script muestra `New-NetFirewallHyperVRule ... No se puede crear un archivo que ya
  existe`, la regla de Hyper-V ya existía: no es un fallo real.

Para deshacerlo todo (volver a NAT y borrar las reglas): `.\expose-backend-lan.ps1 -Remove`
y luego `wsl --shutdown`.

Comprobar que `mirrored` está activo, en [WSL]:

```bash
ip -4 -br addr
```

`eth0` debe tener la misma IP que tu PC en la red (p. ej. `192.168.1.15`). Si ves una IP
tipo `172.x.x.x`, sigue en modo NAT.

---

## 2. Configurar e iniciar el backend

### Primera instalación

Desde Ubuntu/WSL, con Python y COLMAP instalados:

```bash
cd ~/ScanIt
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
colmap -h
mkdir -p ~/.config/scanit
cp -n backend/r2.env.example ~/.config/scanit/r2.env
chmod 600 ~/.config/scanit/r2.env
```

En `~/.config/scanit/r2.env`, completa los cuatro campos `SCANIT_R2_*` con el
bucket privado, su endpoint S3 y las credenciales de un token con acceso al bucket.
Carga la configuración en cada terminal que inicie la API, el worker o el comando de CORS:

```bash
source ~/.config/scanit/r2.env
```

Si quieres cargarla automáticamente al abrir Bash, añade el bloque de
`backend/scanit.bashrc.example` a tu `~/.bashrc`. La API y el worker reciben
las variables exportadas de la terminal. Mantén las credenciales fuera del proyecto.
El estado local de firma de xtool se prepara con la cuenta Apple de cada persona.

### Arranque

**[WSL]**, después de cargar la configuración de R2:

```bash
cd ~/ScanIt
SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

- Arranca la API (`uvicorn`) y el worker (COLMAP) como procesos separados. Déjala abierta;
  con `Ctrl+C` se detiene todo.
- Variables opcionales: `SCANIT_PORT` (por defecto `8000`). Sin `SCANIT_HOST` escucha solo
  en `127.0.0.1` y el iPhone no podrá conectar.
- Con los cuatro campos de R2 vacíos se puede procesar localmente y los escaneos
  quedan `NOT_PUBLISHED`. Una configuración parcial de R2 impide iniciar el backend.
- Si falta el permiso de ejecución: `chmod +x scripts/run-backend.sh`.

### Modos del modelo (estructura / detalle / ambos)

Desde la app, en la pantalla de revisión, antes de "Subir y procesar", eliges el modelo 3D:

| Modo | Qué obtienes | Cuánto tarda |
|---|---|---|
| **Estructura** (por defecto) | Habitación cerrada: suelo, techo y paredes | El más rápido: no usa MVS ni Docker |
| **Detalle** | Malla densa con muebles y objetos | Mucho más: ~40 min extra con MVS en Docker |
| **Ambos** | Las dos capas; el visor muestra primero la estructura y puedes cambiar | Igual que Detalle |

Debajo del selector está el interruptor **Alinear paredes (esquinas a 90°)** (apagado por defecto): endereza las
paredes casi perpendiculares para que una habitación rectangular salga como rectángulo. Si tu habitación no es
rectangular, déjalo apagado. Una pared muy inclinada (más de 20°) no se toca.

Con **Estructura** no necesitas Docker ni CUDA. **Detalle** y **Ambos** solo funcionan si el backend se arranca
con el MVS (ver más abajo). En el visor, si el modelo trae las dos capas aparece **Estructura | Detalle | Ambos**
en la barra de botones.

**Sin CUDA (tu caso actual):** tu COLMAP no tiene CUDA y el MVS falla con
`MVS_CUDA_UNAVAILABLE`. Arranca el backend con el MVS desactivado:

```bash
SCANIT_MVS_ENABLED=false SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

El job termina con la nube dispersa del SfM y el resultado trae la advertencia
`DENSE_CLOUD_NOT_AVAILABLE`. Cuando tengas una build de COLMAP con CUDA, quita la variable.

**Con CUDA mediante Docker (nube densa, mejor modelo):** necesitas Docker Desktop abierto, con la
integración de WSL activada (Settings → Resources → WSL integration → Ubuntu). Solo el MVS usa Docker;
el SfM sigue en tu COLMAP local:

```bash
cd ~/ScanIt
SCANIT_COLMAP_MVS_BINARY="$PWD/scripts/colmap-docker.sh" SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

Lanza el comando desde la raíz del repositorio. `SCANIT_COLMAP_MVS_BINARY` indica al
worker que ejecute en Docker la corrección de imágenes, PatchMatch y la fusión. El script
inicia un contenedor con GPU y monta el directorio de datos en la misma ruta absoluta
para que el worker y COLMAP puedan usar los mismos archivos. El SfM sigue usando COLMAP
local. Si tienes un ejecutable local compatible con CUDA, puedes usarlo para MVS sin Docker.
Para Estructura, el flujo por defecto usa SfM y omite MVS.

Antes del primer escaneo denso, comprueba desde WSL que Docker y la GPU estén disponibles:

```bash
docker info
nvidia-smi
docker pull colmap/colmap:latest
scripts/colmap-docker.sh -h
```

La ayuda de COLMAP debe identificar una compilación con CUDA. Si cambias
`SCANIT_DATA_DIR` (por defecto `backend/data`), usa una ruta absoluta donde tu
usuario pueda escribir. Si necesitas otra imagen de COLMAP compatible, indica su
etiqueta en `SCANIT_COLMAP_IMAGE` y descárgala antes de arrancar.

El MVS tarda unos **40 minutos** con ~100 imágenes (GPU al 100 %, ~86 °C): no uses la GPU para otra cosa
mientras tanto. Primera vez: `docker pull colmap/colmap:latest` (9 GB). No pongas `SCANIT_MVS_ENABLED=false`
a la vez.

Comprobar que responde:

- Desde el PC (**navegador de Windows**): `http://127.0.0.1:8000/health` →
  `{"status":"ok","service":"scanit-api",...}`
- Desde el iPhone (Safari, **con el Wi‑Fi conectado a la misma red**):
  `http://<IP del PC>:8000/docs`

> Desde el propio PC, la IP de la red (`192.168.1.x`) puede no cargar en modo `mirrored`.
> Es normal: para probar en el PC usa `127.0.0.1`; la IP de la red es para el iPhone.

### CORS de R2 (una vez, o si cambias de origen)

Para que el visor consulte el bucket. **[WSL]**:

```bash
cd ~/ScanIt/backend
source .venv/bin/activate
source ~/.config/scanit/r2.env
python -m scanit.publication cors
```

La plantilla incluye `http://127.0.0.1:5173` y `scanit-viewer://app`. Si cambia
el origen del visor, actualiza `SCANIT_VIEWER_ORIGINS`, reinicia el backend y
vuelve a aplicar CORS al bucket privado.

---

## 3. Iniciar el front web

**[WSL]**, en otra terminal:

```bash
cd ~/ScanIt/web
cp -n vite.env.example .env.local
npm ci
npm run dev
```

Abre `http://127.0.0.1:5173` en el navegador del PC. En `web/.env.local`,
`VITE_SCANIT_API_BASE_URL` apunta al backend en `http://127.0.0.1:8000` por defecto.
Es una URL pública para el cliente. Las credenciales de R2 se configuran en el backend.

Otros comandos del front:

```bash
npm test          # pruebas unitarias (Vitest)
npm run build     # compilación de producción
```

Panel de la web: "Hoja de marcadores ArUco" para descargar el PDF imprimible.

---

## 4. Compilar la app iOS y generar el `.ipa`

**[WSL]**, siempre con el backend ya probado:

```bash
cd ~/ScanIt

# 1) Solo si cambiaste algo en web/ (el visor va dentro de la app):
scripts/build-viewer.sh          # requiere Node >= 22.22

# 2) Compilar la app:
cd ScanIt
xtool dev build --ipa            # genera ScanIt/xtool/ScanIt.ipa
xtool dev build --ipa --sign     # igual, pero firmado (requiere tu cuenta de Apple en xtool)
```

- `xtool dev build` **sin** `--ipa` solo genera `ScanIt/xtool/ScanIt.app`. Con `--ipa` genera
  el `.ipa`. Otras opciones: `-s/--sign` (firma) y `-c release` (compilación release).
- Sin `--sign` el `.ipa` queda sin firmar: fírmalo con la herramienta con la que lo instales.
- Comprueba la fecha de `ScanIt/xtool/ScanIt.ipa` (`ls -l`): un `.ipa` antiguo no incluye
  los cambios nuevos.
- `xtool dev` (sin `build`) compila, firma, instala y ejecuta en el iPhone conectado por cable;
  no necesita el `.ipa`.
- La configuración de xtool está en `ScanIt/xtool.yml` (`bundleID: com.scanit.app`).
- Instalar el `.ipa` en el iPhone depende de tu flujo habitual (xtool, Sideloadly,
  AltStore…). Con certificado gratuito la app caduca a los 7 días y hay que volver a
  firmarla.

### Dirección del backend dentro de la app

La app **no** necesita recompilarse cuando cambia la IP:

1. Pantalla de inicio → sección **"Servidor (backend)"**.
2. Escribe `<IP del PC>:8000` (p. ej. `192.168.1.15:8000`).
3. **Probar conexión** → debe decir "Conexión correcta…".
4. **Guardar**. Se guarda en el iPhone y la usan la subida, el visor 3D y la descarga del
   PDF. **Restaurar** vuelve al valor de `ScanIt/Info.plist` (`SCANIT_API_BASE_URL`,
   actualmente `http://192.168.1.15:8000`).

La primera vez, iOS pide el permiso de **red local**: acéptalo (Ajustes → ScanIt).

---

## 5. IPs y cambios de red

El iPhone necesita la IP del adaptador del PC **que esté conectado**.

| Adaptador del PC | IP actual |
|---|---|
| Ethernet | `192.168.1.15` |
| Wi‑Fi | `192.168.1.5` |

Para ver las IPs actuales, **[PS]**:

```powershell
ipconfig
```

Usa la del adaptador conectado (`Adaptador de Ethernet` o `Adaptador de LAN inalámbrica
Wi-Fi`). **Ignora** `vEthernet (WSL…)` y `172.x.x.x`.

Si cambias de red (otra casa, otro router, pasas de Ethernet a Wi‑Fi):

1. Comprueba que PC e iPhone estén en la **misma red** (mismo router, mismo rango
   `192.168.x.x`). No sirven los datos móviles, la red de invitados ni el aislamiento de
   clientes (AP isolation).
2. Mira la nueva IP del PC con `ipconfig`.
3. Si Windows marcó la red nueva como **Pública**, ejecuta de nuevo la sección 1
   (`-SetPrivate`). Si ya está en Privada no hace falta.
4. Reinicia el backend con `SCANIT_HOST=0.0.0.0 scripts/run-backend.sh`.
5. En la app: "Servidor (backend)" → escribe la IP nueva → **Probar conexión** →
   **Guardar**.

Consejo: reserva la IP del PC en el router (reserva DHCP) para que no cambie.

`localhost` / `127.0.0.1` **nunca** sirve desde el iPhone: apunta al propio teléfono.

---

## 6. Orden recomendado para una sesión de escaneo

1. [PC] Conecta el PC a la red; comprueba que está en **Privada**.
2. [WSL] Carga `~/.config/scanit/r2.env` y arranca el backend desde la raíz. Usa el comando básico para Estructura o el comando con MVS y CUDA para Detalle/Ambos.
3. [WSL] (opcional) otra terminal → `cd web && npm run dev`.
4. [iPhone] Conecta el Wi‑Fi a la misma red. En Safari abre `http://<IP>:8000/docs`.
5. [iPhone] App → "Servidor (backend)" → **Probar conexión**.
6. [iPhone] "Nuevo escaneo" → "Descargar hoja (PDF)" (si aún no la imprimiste; imprime al
   **100 %**, sin "ajustar a página") → "Usar referencia".
7. [iPhone] Paso 1: captura los marcadores 0 y 1 → "Continuar con la habitación" →
   Paso 2: recorre la habitación → "Revisar y enviar".
8. Espera el procesamiento; abre "Ver modelo 3D" (requiere R2 configurado).

La hoja ArUco también se genera por línea de comandos, **[WSL]**:

```bash
cd ~/ScanIt/backend && source .venv/bin/activate
python -m scanit.aruco_sheet --marker-side-cm 10 --paper letter -o /tmp/hoja.pdf
```

---

## 7. Pruebas (opcional)

**[WSL]**

```bash
cd ~/ScanIt/backend && source .venv/bin/activate && python -m pytest -q
cd ~/ScanIt/web && npm test
```

`test_no_secrets_in_the_repository` falla mientras exista `web/.env.local` (fallo
conocido, no relacionado con el código).

---

## 8. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| Safari del iPhone se queda cargando | iPhone sin Wi‑Fi o en otra red | Conectar al Wi‑Fi de la misma red (secc. 5) |
| Safari no carga y el iPhone sí está en la red | Red del PC en **Pública**, o `wsl --shutdown` sin hacer | Secc. 1 |
| `Permission denied` al ejecutar `run-backend.sh` | Falta permiso de ejecución | `chmod +x scripts/run-backend.sh` |
| Script `.ps1` "no está firmado digitalmente" | Política de ejecución | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force` |
| "Probar conexión" falla pero Safari sí carga | Permiso de red local de iOS | Ajustes → ScanIt → Red local |
| "responde, pero no es el backend de ScanIt" | IP o puerto equivocado | Revisar la IP con `ipconfig` y el puerto `8000` |
| Job falla con `COLMAP_BANNER_UNRECOGNIZED` y `permission denied ... docker.sock` | La terminal donde corre el backend se abrió antes de que tu usuario entrara en el grupo `docker` | Cierra esa terminal y abre una nueva (comprueba con `id` que aparece `docker`) |
| Escaneos `NOT_PUBLISHED` | Variables R2 sin cargar | Carga `~/.config/scanit/r2.env` y reinicia la API y el worker |
| `MVS_CUDA_UNAVAILABLE` | El ejecutable de MVS carece de CUDA | Configura el script Docker o un ejecutable compatible. Estructura puede generarse sin MVS |
| La IP en la app dejó de funcionar | Cambió la IP del PC o de red | Secc. 5 |

---

## 9. Qué no está verificado

- Captura, etapa de referencia, descarga/AirPrint del PDF y "Probar conexión" en el
  iPhone: probar y confirmar.
- La impresión real de la hoja al 100 % (mide el lado y la regla de 10 cm).
- Publicación contra Cloudflare R2 real y el visor 3D dentro de la app.
- La instalación del `.ipa` en el dispositivo depende de tu entorno de firma.
- Los umbrales de la etapa de referencia (`minReferenceFrames = 12`,
  `maxReferenceFrames = 40`) son provisionales.

### Verificación de las plantillas de entorno

- `bash -n` sobre los ejemplos de Bash y los scripts de backend y COLMAP:
  se espera que pasen la comprobación de sintaxis.
- `git check-ignore backend/r2.env web/.env.local`: ambos archivos locales
  quedan ignorados. Las plantillas se pueden añadir a Git.
- En el equipo donde se instale el proyecto, comprueba la API con `/health` y
  confirma que `scripts/colmap-docker.sh -h` muestra una compilación con CUDA.
  Queda pendiente ejecutar un escaneo completo, comprobar el visor en un iPhone
  físico y verificar la publicación en un bucket R2 configurado para ese equipo.
