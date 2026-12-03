# Web — visor Three.js (Task 013)

Visor 3D del MVP. Muestra el `model.glb` de un escaneo publicado, que se descarga
de Cloudflare R2 (bucket **privado**) con una URL prefirmada que le entrega el
backend. Esta versión solo visualiza: sin mediciones, error ni edición (Tasks
014/015).

## Cómo obtiene el modelo

```text
GET {backend}/scans/{scan_id}/models      contrato: docs/contracts/storage-and-result.md
   ↓  artefactos con storage_key + url prefirmada + url_expires_at (solo si PUBLISHED)
fetch(url)  →  GLB  →  GLTFLoader  →  Three.js
```

- `src/modelsApi.js` consume el contrato de `GET /models` y valida su forma.
- `src/artifactSession.js` guarda las URLs **solo en memoria** y las renueva
  volviendo a llamar a `GET /models` cuando faltan menos de 30 s para que caduquen.
- `src/assetLoader.js` descarga el artefacto; si el almacenamiento responde 401/403
  (o falla la red porque la respuesta de error no lleva cabeceras CORS) pide
  URLs nuevas y reintenta **una** vez. Comprueba tamaño y SHA-256 con los valores
  del contrato.
- `src/viewer.js` es la escena: cámara, luces, `OrbitControls` (rotar, zoom, pan),
  encuadre automático, malla o nube de puntos (la primitiva `POINTS` del GLB).
- `src/metadata.js` lee `result.json` solo para informar: método de
  reconstrucción, fuente de escala, estado de calibración, estado métrico y unidad
  (`arbitrary_unit` si no hay escala). Un modelo disponible no implica mediciones
  validadas.

El navegador **nunca** conoce las claves de R2: solo recibe URLs prefirmadas de
lectura con caducidad. Esas URLs no se guardan (ni almacenamiento del navegador,
ni cookies, ni caché HTTP), no se escriben en la consola ni en la página, y las
peticiones van sin cookies (`credentials: 'omit'`, `cache: 'no-store'`).

## Configuración

| Qué | Cómo |
|---|---|
| URL del backend | `VITE_SCANIT_API_BASE_URL` al construir (p. ej. `http://127.0.0.1:8000`). No es un secreto. |
| Escaneo | `?scan=scan-xxxxxxxxxxxx` en la URL, o el cuadro de texto de la página |
| Solo en desarrollo | `?api=http://...` sobrescribe la URL del backend (desactivado en la versión construida) |

El backend debe permitir el origen del visor (`SCANIT_VIEWER_ORIGINS`, solo `GET`)
y el bucket R2 también (`python -m scanit.publication cors`).

## Uso

Requiere Node ≥ 22.22 (en WSL2; ver `docs/development-environment.md`).

```bash
cd web
npm install
VITE_SCANIT_API_BASE_URL=http://127.0.0.1:8000 npm run dev      # http://127.0.0.1:5173/?scan=<scan_id>
npm test                                                         # pruebas unitarias y de integración (Vitest)
npm run test:e2e                                                 # Chromium real con WebGL (Playwright)
npm run build                                                    # dist/
```

Backend para el visor:

```bash
export SCANIT_VIEWER_ORIGINS=http://127.0.0.1:5173
uvicorn scanit.app:create_app --factory --host 127.0.0.1 --port 8000
```

## Navegación y mediciones (Task 015)

Tres modos sobre el mismo visor: **Inspección** (órbita, zoom, pan; el objetivo no sale del recinto),
**Recorrido** (primera persona dentro de la habitación: WASD/flechas o joystick táctil, arrastrar para mirar,
limitado al suelo detectado) y **Medir** (toca dos puntos; se imanta a las esquinas detectadas). Las
mediciones del `result.json` se dibujan sobre el modelo y se listan con su valor, su estado métrico
(`Escala por referencia` / `Escala aproximada` / `Sin escala`), su error frente a `M_real` y sus advertencias.
Sin escala los valores van en `u.a.`, nunca en metros. Detalle en `docs/tasks/015-navigation-3d.md`.
En el navegador, abre **Mediciones**, elige una cota y usa **Registrar medida real**.
Introduce la distancia física en metros y guarda con una sesión de edición autorizada.
El backend calcula y devuelve el error.

## Modo embebido (app iOS, Task 014)

La app iOS carga este mismo visor, empaquetado (`scripts/build-viewer.sh`), en un `WKWebView`
sobre el esquema `scanit-viewer://app/`. El código nativo inyecta
`window.__SCANIT_CONFIG__ = {apiBaseUrl, scanId, embedded: true}` (tiene prioridad sobre el resto)
y recibe los estados de carga por el handler `scanitViewer` (`src/bridge.js`). En modo embebido
no hay formulario ni título: la vista 3D ocupa toda la pantalla, con una hoja de información
plegable. Táctil: un dedo gira, pellizco = zoom, dos dedos = pan, doble toque = reencuadrar.
La política de contenido que aplica la app está en `native/csp.txt`. El origen
`scanit-viewer://app` debe incluirse en `SCANIT_VIEWER_ORIGINS` y en el CORS del bucket.

## Limitaciones

- **Visor fuera de la red local.** Las URLs las firma el backend, así que el visor
  necesita alcanzar `GET /models`. La API de procesamiento solo se expone en la red
  local de desarrollo y nunca a Internet (MVP-SCOPE §6), de modo que hoy el visor
  funciona en esa red. Cómo servirlo desde fuera queda por decidir; no se resuelve
  en esta task.
- El registro de medidas reales se asocia a cotas calculadas del escaneo.
- Las URLs prefirmadas duran 900 s por defecto (`SCANIT_PRESIGNED_URL_TTL_SECONDS`);
  el visor las renueva al descargar, no mientras el modelo ya está cargado.
- El visor carga el GLB completo en memoria; no hay carga progresiva.
