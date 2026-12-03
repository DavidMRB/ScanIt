# Task 013 — Visor Three.js

## Specs
- 07-3d-models.md
- 09-web-application.md

## Tipo
**MVP / visualización**

## Objetivo
Crear el visor web del modelo independientemente de su origen.

## Implementar
- escena;
- carga GLB;
- cámara;
- iluminación;
- orbit controls;
- panel de mediciones;
- estado de calibración;
- método de reconstrucción.

## Criterios
- Modelo visible.
- Rotación, zoom y pan funcionan.
- Se distingue si las mediciones están calibradas.

## Alcance acordado

Por decisión del usuario, esta task deja **solo el visor**: sin herramientas de
medición, sin comparación de error, sin edición y sin nuevas APIs (eso es de las Tasks
014/015). El "panel de mediciones" de la lista anterior se limita a **informar del estado
de calibración y del método de reconstrucción** (leídos de `result.json`); no muestra ni
calcula mediciones.

## Implementación

Proyecto Vite en `web/` (JavaScript ES, Three.js 0.186). Detalle y comandos en
[`web/README.md`](../../web/README.md).

- Flujo: `GET /scans/{id}/models` → `storage_key` + URL prefirmada →
  `fetch` del GLB → `GLTFLoader.parse` → escena. Es el contrato ya documentado en
  `docs/contracts/storage-and-result.md`; no se creó ninguno nuevo.
- Renovación: `ArtifactSession` guarda las URLs en memoria y las renueva con otra
  llamada a `GET /models` si faltan menos de 30 s para caducar o si la descarga falla
  por caducidad (401/403, o fallo de red de una respuesta de error sin cabeceras CORS);
  un único reintento, con peticiones simultáneas compartidas. Si tras renovar sigue
  denegado, error explícito (`DOWNLOAD_DENIED`).
- Integridad: se comprueba `size_bytes` y `sha256` del contrato.
- Visualización: malla o nube de puntos (`POINTS`) con colores por vértice, órbita,
  zoom y pan (`OrbitControls`), encuadre automático y botón "Reencuadrar", luces
  hemisférica y direccional (los materiales del backend son `unlit`), fondo oscuro,
  ajuste de tamaño y liberación de recursos al cambiar de modelo.
- Ejes y unidades: el GLB ya viene en `scanit-right-handed-y-up` = convención de glTF;
  no hay conversión. El visor no asume metros: `result.json` indica `m` o
  `arbitrary_unit`.
- Interfaz mínima: identificador del escaneo, estado (`idle`, `loading` con porcentaje,
  `loaded`, `error` con mensaje y `role="alert"`), panel con escaneo, modelo, contenido
  (triángulos o puntos), método de reconstrucción, fuente de escala, estado de
  calibración, estado métrico (etiquetas de MVP-SCOPE §6), unidad y avisos. Todo texto del
  backend se escribe con `textContent` (nunca como HTML). `result.json` es informativo: si
  falla, el modelo sigue visible.
- Backend: **un único cambio necesario** (incompatibilidad real): CORS de solo lectura
  (`GET`, sin credenciales) para `SCANIT_VIEWER_ORIGINS` en la API, porque el navegador
  del visor consulta `GET /models` desde otro origen. Rechaza `*`. Sin variables, CORS
  desactivado. (`app.py`, `tests/test_cors.py`).
- Seguridad: ninguna credencial de R2 en el frontend; sin URLs permanentes; sin
  almacenamiento persistente para artefactos ni consola; peticiones sin cookies ni caché; el HTML envía
  `no-referrer`. El bucket sigue privado.
- La URL del backend es configurable (`VITE_SCANIT_API_BASE_URL`; `?api=` solo en
  desarrollo para que un enlace no pueda apuntar el visor a otro backend).

## Limitaciones

- **Visor fuera de la red local:** las URLs las firma el backend, así que el visor debe
  alcanzar `GET /models`. La API no se expone a Internet (MVP-SCOPE §6): hoy funciona en la
  red local. No se resuelve aquí; sigue por decidir.
- Las URLs se renuevan al descargar, no mientras el modelo ya está en pantalla (no hay
  descargas posteriores en esta versión).
- Sin carga progresiva ni compresión del GLB; sin texturas (el contrato no las contempla).
- `three` pesa ~650 kB minificado (sin dividir en fragmentos).

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # API, incluido el CORS del visor
cd web && npm install && npm test                              # 73 pruebas (Vitest + jsdom)
cd web && npx playwright install chromium && npm run test:e2e  # 6 pruebas en Chromium real (WebGL por software)
cd web && npm run build && npm run preview                     # el visor arranca
```

Resultado: backend 139 pruebas, web 73 pruebas unitarias y de integración, 6 E2E en
Chromium, `vite build` correcto y servidor de desarrollo arrancando (`GET /` 200). Los E2E usan
un Chromium real con WebGL (SwiftShader), el visor **construido** y el backend y el bucket
**simulados** con `page.route`; GLB y `result.json` son los que genera el exportador real
del backend (`web/tests/fixtures/make_fixtures.py`).

**Pendiente en tu máquina:** abrir el visor en tu navegador con GPU contra un escaneo
**publicado de verdad en R2** (backend y worker con `SCANIT_R2_*`), comprobar el CORS del
bucket y del backend desde tu origen, la descarga con la URL prefirmada real y su
renovación al caducar, y la fluidez con un GLB real de fotogrametría (millones de puntos).
Tampoco se probó en Safari ni en el `WKWebView` (Task 014).
