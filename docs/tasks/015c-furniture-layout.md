# Task 015c — Distribución de muebles

En Estructura y Ambos, el visor web permite colocar muebles de un catálogo
local básico y ajustar su ancho, fondo, altura y giro. La edición requiere
la autorización de la Task 015b. La referencia de posición es el plano de
suelo y sus coordenadas X y Z del resultado, en metros. La base está en la
coordenada Y del suelo. El punto de apoyo debe quedar dentro del recinto.

El panel permite encuadrar la planta, preparar un mueble y colocarlo con el
ratón, seleccionar piezas, moverlas y quitarlas. El iPhone muestra los muebles
guardados durante la inspección y el recorrido. El catálogo usa geometría
básica de ScanIt. La primera versión comprueba el punto de apoyo y permite
comprobar visualmente las distancias y los cruces entre objetos.

`GET /models` devuelve `furniture_design`. `PUT /scans/{scan_id}/furniture`
guarda las piezas junto a una revisión por escaneo. Exportar desde web incluye
los muebles visibles junto al modelo y sus acabados. El diseño editable vive
en SQLite.

El panel «Muebles» permanece visible en el visor web aunque el modelo no
cumpla los requisitos; muestra el motivo y desactiva la edición. Requiere un
piso reconstruido horizontal en metros, una capa Estructura en el GLB y que
`GET /models` incluya `furniture_design`. El visor integrado en iOS mantiene
ocultos los controles de edición.

## Validación

- `cd web && npm test` y `npm run build`: 170 pruebas aprobadas y visor compilado.
- `backend/.venv/bin/python -m pytest -p no:cacheprovider -q backend/tests/test_edit_auth.py backend/tests/test_finish_design.py backend/tests/test_cors.py`: nueve pruebas aprobadas. Se comprobó que solo una sesión autorizada puede guardar y que el backend rechaza anclajes fuera del piso.
- Chromium con una copia temporal de `scan-824ea076033b`: bloqueo inicial,
  QR y aprobación con clave de prueba, colocación, arrastre, giro, guardado,
  visualización móvil sin controles de edición y exportación GLB con el giro.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build --ipa`: IPA compilado
  y visor empaquetado verificado. Queda pendiente probar la confirmación y la
  visualización en el iPhone físico. La prueba usó WebGL por software y
  almacenamiento local simulado, sin GPU física ni escrituras en R2.
