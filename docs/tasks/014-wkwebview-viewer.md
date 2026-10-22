# Task 014 — Visor Three.js en WKWebView

> **MVP-SCOPE §8:** el visor iOS reutiliza Three.js dentro de `WKWebView`.

## Specs
- 01-ios-application.md
- 07-3d-models.md

## Tipo
**MVP / visualización**

## Objetivo
Visualizar en iPhone el GLB y `result.json` generados por el camino
fotogramétrico del MVP.

## Implementar
- carga del modelo;
- cámara;
- iluminación;
- controles;
- mediciones;
- estado de calibración;
- controles táctiles y base para navegación.

## Criterios
- El modelo se visualiza.
- El usuario puede inspeccionarlo.
- Las mediciones muestran su estado de validación.

RealityKit nativo y USDZ quedan fuera del MVP.

## Alcance acordado

La 014 se construye **sobre el visor de la 013** (mismo código, mismo flujo `GET /models` →
URL prefirmada → GLB, misma renovación de URLs); no hay un segundo visor ni un flujo
paralelo. Las herramientas de **medición y el error** (puntos, líneas, valores, `M_real`)
son de las Tasks 015 y siguientes: en la 014 el estado de validación se muestra con (a) la
hoja de información del visor (estado de calibración, estado métrico, unidad y avisos) y
(b) la lista de mediciones con su `metric_status` que la pantalla de resultado nativa ya
muestra desde la Task 006d. Sin cambios en el contrato de artefactos ni en 012b.

## Implementación

### Visor web (`web/`), modo embebido

- `src/config.js`: acepta la configuración inyectada `window.__SCANIT_CONFIG__ =
  {apiBaseUrl, scanId, embedded}` (solo el código nativo puede escribirla; se valida igual
  que el resto y tiene prioridad). `embedded` solo es verdadero si la app lo indica.
- `src/bridge.js`: puente **de salida** hacia el `WKScriptMessageHandler` `scanitViewer`:
  `{type: "ready"}` y `{type: "state", state, message}` (`idle|loading|loaded|error`). Los
  mensajes llevan solo textos de estado propios; nunca URLs ni datos del modelo. Sin
  handler (navegador normal) no hace nada.
- `src/viewer.js`: táctil explícito (`ONE: ROTATE`, `TWO: DOLLY_PAN`: un dedo gira,
  pellizco = zoom, dos dedos = pan) y doble toque = reencuadrar.
- Diseño móvil/embebido (`style.css`, `index.html`): vista 3D a pantalla completa, barra
  superior solo con estado y botones, hoja de información plegable (`aria-expanded`),
  `safe-area-inset-*`, sin zoom ni rebote de la página, selección y callout desactivados.
- `native/csp.txt`: política de contenido que aplica la app (ver abajo); es la **misma** que
  se prueba en Chromium.

### App iOS (`ScanIt/Sources/ScanIt/Viewer/`, `ScanSession/FlowViews.swift`)

- Empaquetado: `scripts/build-viewer.sh` construye `web/` (sin URL de backend) y lo copia a
  `Resources/Viewer/` (declarado como recurso en `Package.swift`; su contenido no se
  versiona). Sin él, el visor muestra "El visor 3D no está incluido en la app".
- `ViewerSchemeHandler` sirve el visor en `scanit-viewer://app/` (`WKURLSchemeHandler`):
  sin servidor y sin `file://` (cuyo origen opaco impediría el CORS). Valida la ruta
  (`ViewerAssets.relativePath`: sin `..`, `.`, separadores ni codificación inválida), solo lee
  de la carpeta `Viewer`, y añade `Content-Security-Policy`, `Cache-Control: no-store`,
  `Referrer-Policy: no-referrer` y `nosniff`.
- `ViewerWebView`: `WKWebView` con almacén **no persistente**, navegación limitada al esquema
  del visor (el resto se cancela), `WKUserScript` que inyecta la configuración al inicio
  (JSON serializado) y manejador débil del puente. `ViewerBridge` (observable) refleja el
  estado; `ViewerScreen` añade "Cerrar" y un error nativo con "Reintentar" (recarga el visor,
  que pide URLs nuevas).
- `ResultView`: botón "Ver modelo 3D" solo si `/models` dice `PUBLISHED`; si no, explica que no
  está publicado. La app **no maneja URLs de R2 ni claves**: solo indica backend y `scan_id`.
- `ViewerConfiguration` (sustituye al antiguo `ViewerSource`, que guardaba URLs): valida
  `scan_id` (`^[A-Za-z0-9_-]{1,64}$`) y la URL del backend (http/https, sin credenciales).

### Configuración necesaria

El origen del visor de la app es **`scanit-viewer://app`**. Debe figurar en
`SCANIT_VIEWER_ORIGINS` (CORS del backend, solo `GET`) y en el CORS del bucket
(`python -m scanit.publication cors`), p. ej.
`SCANIT_VIEWER_ORIGINS=http://127.0.0.1:5173,scanit-viewer://app`. La política de contenido
solo permite conectar con el origen del backend y con `https://*.r2.cloudflarestorage.com`;
si se usa otro proveedor S3, hay que ajustar `web/native/csp.txt`.

## Limitaciones

- **Sin compilar ni ejecutar en iPhone:** no hay toolchain Swift en este entorno. El código
  Swift se revisó a mano contra Swift 6; la parte web equivalente sí se probó (ver abajo).
- Que WebKit envíe `Origin: scanit-viewer://app` en `fetch` hacia el backend y R2, que acepte
  la CSP con el esquema propio y los módulos `crossorigin` servidos por el manejador, y que
  `xtool` empaquete `Resources/Viewer` (`Bundle.module`) **no se ha podido comprobar**.
- Las limitaciones de la 013 siguen: visor fuera de la red local (las URLs las firma el
  backend), URLs renovadas al descargar y no con el modelo ya en pantalla, GLB completo en memoria.
- Sin mediciones interactivas, recorrido virtual ni edición (Task 015).

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest        # 140 pruebas
cd web && npm test                                                  # 89 pruebas (Vitest + jsdom)
cd web && npm run test:e2e                                          # 13 pruebas en Chromium táctil y móvil
scripts/build-viewer.sh                                             # empaqueta el visor para la app
cd ScanIt && xtool dev build && xtool dev                           # en tu máquina, con iPhone
```

Verificado: pruebas de configuración inyectada, puente nativo (mensajes, ausencia de URLs,
fallo del lado nativo), modo embebido, hoja plegable, táctil (configuración y doble toque), y
la política de contenido. En Chromium (iPhone 14, táctil real por CDP): carga del escaneo
inyectado, avisos al código nativo, gestos de un dedo, pellizco y doble toque, sin
desplazamiento ni zoom de página, hoja con estado de calibración (validado y sin escala) y que
el visor funciona con la CSP de la app sin violaciones y la CSP bloquea conexiones a otros
orígenes, scripts inline y marcos. El empaquetado (`build-viewer.sh`) produce `index.html`,
`assets/` y `csp.txt`.

**Pendiente en tu máquina (iPhone y R2 reales):**

1. `scripts/build-viewer.sh` y `xtool dev build`: comprobar que `Resources/Viewer` se
   empaqueta y que `Bundle.module` lo encuentra.
2. Abrir un escaneo publicado en el iPhone: que el visor cargue desde `scanit-viewer://app`,
   que `fetch` al backend (HTTP en la red local, ATS y permiso de red local) y a R2 funcione con
   `SCANIT_VIEWER_ORIGINS` y el CORS del bucket incluyendo `scanit-viewer://app`, y que la CSP
   no bloquee nada.
3. Gestos con dedos reales (rotación, pellizco, pan, doble toque), rendimiento con un GLB real
   y la hoja de información con la barra de Safari/notch.
4. Cerrar la app a mitad de la descarga y "Reintentar" tras caducar la URL.
