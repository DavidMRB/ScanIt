# ScanIt

ScanIt es un prototipo académico de reconstrucción métrica de habitaciones pequeñas con un **iPhone 14 estándar, sin LiDAR**. La app guía la captura, un computador procesa las imágenes y el modelo se abre en iOS y en el navegador. Permite explorar el espacio, consultar cotas y comparar el resultado con medidas físicas.

El alcance del proyecto está en [MVP-SCOPE.md](docs/MVP-SCOPE.md). La [guía de ejecución](GUIA-EJECUCION.md) detalla la configuración de Windows, WSL2, la red local y la instalación en el iPhone.

## 1. Manual técnico

### Componentes y flujo de datos

| Componente | Tecnología | Responsabilidad |
| --- | --- | --- |
| App iOS | Swift, SwiftUI y ARKit | Guía la captura y selecciona fotogramas con imágenes, poses e intrínsecos. Envía los fotogramas por lotes y muestra el estado del trabajo. |
| API y almacenamiento local | FastAPI y SQLite | Registra escaneos, trabajos, mediciones y diseños. Conserva los archivos de captura en disco. |
| Worker de reconstrucción | COLMAP, OpenCV y Open3D | Reconstruye la escena por fotogrametría, detecta las referencias ArUco, aplica la escala disponible y genera la geometría y las mediciones. |
| Almacenamiento de resultados | Cloudflare R2 privado | Aloja `model.glb` y `result.json`. La API genera enlaces temporales de lectura para el visor. |
| Visor | JavaScript y Three.js | Carga los artefactos y permite inspeccionar, recorrer, medir y editar. iOS reutiliza el visor dentro de `WKWebView`. |

```mermaid
flowchart LR
    IOS["iPhone · captura guiada"] --> API["API local · FastAPI"]
    API --> STORE["SQLite y archivos locales"]
    STORE --> WORKER["Worker · COLMAP, OpenCV y Open3D"]
    WORKER --> R2["Cloudflare R2 privado · GLB y JSON"]
    API --> VIEWER["Visor web y iOS"]
    R2 --> VIEWER
```

La captura y los estados del trabajo se guardan en `backend/data/` o en el directorio indicado por `SCANIT_DATA_DIR`. La ficha de **Mis escaneos** se guarda en el iPhone. El código `scan-…` permite cargar el modelo publicado desde el visor web usando el mismo backend.

### Requisitos

- **iPhone:** iPhone 14 estándar como equipo de referencia, iOS 17 o superior, permisos de cámara y red local.
- **Computador:** Ubuntu en WSL2 para el entorno documentado, Python con soporte para las versiones de [requirements.txt](backend/requirements.txt), COLMAP local y Node.js 22.22 o superior. Consulta el [entorno de desarrollo](docs/development-environment.md) para conocer las versiones comprobadas.
- **Instalación de iOS:** xtool con el SDK de iOS y un entorno Swift compatible con el proyecto. La instalación de desarrollo necesita una firma válida para el iPhone.
- **Resultados en el visor:** bucket privado de Cloudflare R2 con credenciales en el backend. Para la etapa densa se requiere COLMAP con CUDA, disponible como ejecutable local compatible o mediante Docker con acceso a la GPU.
- **Red:** el iPhone y el PC deben alcanzar el backend por la red privada. En Windows consulta la configuración de [WSL en modo mirrored](GUIA-EJECUCION.md#1-configuración-de-red-de-wsl-modo-mirrored). Mantén la API de procesamiento fuera de Internet.

## 2. Preparación y arranque

### Backend y R2

Ejecuta desde la raíz del repositorio en Ubuntu/WSL:

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
colmap -h

mkdir -p ~/.config/scanit
cp -n backend/r2.env.example ~/.config/scanit/r2.env
chmod 600 ~/.config/scanit/r2.env
```

Completa el bucket, endpoint y credenciales en `~/.config/scanit/r2.env`. En `SCANIT_VIEWER_ORIGINS`, incluye el origen exacto del visor web, por ejemplo `http://127.0.0.1:5173`, y `scanit-viewer://app` para iOS. Si configuras R2 por primera vez o cambias los orígenes, aplica CORS al bucket:

```bash
source ~/.config/scanit/r2.env
(cd backend && .venv/bin/python -m scanit.publication cors)
SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

El script inicia la API y el worker. Comprueba `http://127.0.0.1:8000/health` en el PC. Desde el iPhone usa la IP local del PC, seguida de `:8000/health`. En la app, entra a **Servidor (backend)**, escribe esa IP, pulsa **Probar conexión** y guarda el ajuste. El puerto se puede cambiar con `SCANIT_PORT`.

### Modos de reconstrucción

| Modo | Resultado | Procesamiento habitual |
| --- | --- | --- |
| **Estructura** | Representación de suelo, paredes y techo | SfM con COLMAP local y extracción de superficies con Open3D. |
| **Detalle** | Malla fotogramétrica de superficies y objetos capturados | SfM y reconstrucción densa MVS con CUDA. |
| **Ambos** | Estructura y Detalle como capas del mismo GLB | Combina ambos resultados. |

Para delegar MVS a Docker, habilita la integración de Docker con WSL y verifica el acceso a CUDA antes de ejecutar un escaneo denso:

```bash
docker info
nvidia-smi
docker pull colmap/colmap:latest
scripts/colmap-docker.sh -h
```

Con R2 ya cargado en la terminal, inicia el backend desde la raíz:

```bash
SCANIT_COLMAP_MVS_BINARY="$PWD/scripts/colmap-docker.sh" \
  SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

El worker ejecuta SfM con el COLMAP local y envía al contenedor la corrección de imágenes, PatchMatch y la fusión. El script monta el directorio de datos en la misma ruta absoluta del contenedor. Usa **Estructura** si el equipo carece de CUDA para MVS.

### Visor web e instalación en iOS

En otra terminal, desde la raíz:

```bash
cd web
cp -n vite.env.example .env.local
npm ci
npm run dev
```

Abre `http://127.0.0.1:5173` y escribe el código del escaneo. Para la primera compilación en iOS, o después de cambiar el visor, empaqueta sus recursos desde la raíz:

```bash
scripts/build-viewer.sh
cd ScanIt
xtool dev build --ipa --sign
```

El IPA se genera en `ScanIt/xtool/ScanIt.ipa` respecto a la raíz. `--sign` utiliza la configuración de firma de xtool. Si usas `xtool dev build --ipa`, firma el archivo durante la instalación con tu herramienta de desarrollo. Con el iPhone conectado por USB, `xtool dev` permite compilar, firmar e instalar directamente. El [manual de usuario](docs/documentation/ScanIt_Manual_de_Usuario.docx) describe ambos caminos.

## 3. Uso y lectura del resultado

1. En la app, pulsa **Nuevo escaneo**. Para obtener escala en metros, imprime al 100 % la hoja ArUco, mide el lado del marcador y la separación entre centros. Coloca los marcadores en la habitación y mantenlos visibles desde distintos ángulos del mismo recorrido.
2. Sigue la guía de captura y cubre las paredes, el suelo y el techo que quieras medir. En **Revisión** elige el modo de modelo y la forma de la habitación. La opción **Rectangular o cuadrada** ajusta el contorno cuando se detectan paredes compatibles.
3. Espera la reconstrucción y la publicación. Abre **Ver modelo 3D** en Resultado. Para volver a abrir el modelo más adelante, búscalo en **Mis escaneos** o carga su código en el visor web. El menú lateral de iOS concentra las opciones del visor.
4. Usa **Inspección** para girar el modelo, **Planta** para verlo desde arriba, **Recorrido** para moverte dentro y **Medir** para seleccionar dos puntos. Con un piso en metros, la estatura de Recorrido coloca la cámara 15 cm por debajo de la estatura introducida.
5. Para comparar una cota con la habitación, registra la medida física en **Resultado → Mediciones → Registrar M_real** en el iPhone, o **Mediciones → Registrar medida real** en el visor web. Introduce el valor en metros. La API guarda la referencia, calcula los errores y actualiza `result.json`.
6. En **Estructura** o **Ambos**, **Acabados** permite asignar texturas y colores por superficie. **Muebles**, en web, permite distribuir piezas básicas y guardarlas para consultarlas también desde iOS. **Exportar GLB** descarga el diseño visible con sus acabados y muebles.

Para editar desde web, abre **Autorizar edición**, muestra el QR y apruébalo en **Autorizar web** del iPhone vinculado, con Face ID o el código del dispositivo. También puedes aprobarlo desde **Inicio → Autorizar edición web**. La sesión caduca. El navegador debe usar HTTPS o HTTP en loopback. Para vincular un escaneo anterior, consulta la [guía de autorización](docs/tasks/015b-owner-editing.md).

**Cómo interpretar las medidas.** `processing_status` indica el avance del trabajo, `publication_status` indica si se puede abrir desde R2 y el estado métrico describe el origen de la escala. **Escala por referencia** indica que ArUco cumplió los criterios de calibración; la fidelidad se comprueba con una medida física independiente. El error absoluto es `|medida del modelo − medida real|`; el error porcentual divide ese valor por la medida real y multiplica por 100. Los modelos sin escala se expresan en unidades arbitrarias.

## 4. Diagnóstico rápido

| Síntoma | Qué revisar |
| --- | --- |
| El iPhone no conecta | Misma red privada, IP del PC, permiso de red local, firewall y WSL. Comprueba `/health` desde el teléfono. |
| El modelo queda sin publicar | Variables R2 cargadas en la API y el worker, credenciales, acceso al bucket y estado de publicación. |
| `MVS_CUDA_UNAVAILABLE` | El ejecutable de MVS requiere CUDA. Revisa la variable `SCANIT_COLMAP_MVS_BINARY` o usa Estructura. |
| El navegador muestra CORS o `OPTIONS 400` | Comprueba el origen exacto en la API y el bucket. Si la ruta nueva falta en `/docs`, reinicia el backend con el código actualizado. |
| El iPhone muestra que falta el visor | Ejecuta `scripts/build-viewer.sh` y vuelve a generar el IPA. |
| Faltan cotas o la malla tiene huecos | Revisa la cobertura de paredes, suelo y techo y el estado de escala. Las paredes lisas y las oclusiones son casos difíciles para la fotogrametría. |

## 5. Documentación del proyecto

- [Backend y worker](backend/README.md), [visor web](web/README.md) y [recursos del visor iOS](ScanIt/Sources/ScanIt/Resources/Viewer/README.txt).
- [Arquitectura](docs/specs/00-system-architecture.md), [contrato de API](docs/contracts/api.md), [coordenadas del resultado](docs/contracts/spatial-result.md) y [almacenamiento](docs/contracts/storage-and-result.md).
- [Documentación técnica en Word](docs/documentation/ScanIt_Documentacion_Tecnica.docx), [manual de usuario en Word](docs/documentation/ScanIt_Manual_de_Usuario.docx) y [evidencias](docs/documentation/Evidencias/).
- [Validación experimental](docs/tasks/017-validation.md). El desempeño del prototipo depende de la captura y de la reconstrucción. La validación requiere comparar cotas con cinta o láser y repetir escaneos.
