# Task 015d — Orientar la habitación y la vista de planta

En Revisión, «Forma de la habitación» ofrece Automática, Rectangular o
cuadrada e Irregular. Todas las opciones de los jobs nuevos orientan la
reconstrucción con una pared de referencia: se gira la estructura y el
detalle juntos alrededor de Y. Automática e Irregular conservan los ángulos
reconstruidos. Rectangular o cuadrada aplica la tolerancia configurable de
90° cuando el cierre tiene cuatro paredes observadas compatibles con un
rectángulo. Conserva las proporciones. Si no se cumple, conserva el contorno
obtenido y muestra un aviso. Las paredes curvas se representan con segmentos.

El visor compartido permite mostrar la planta con una pared horizontal en
pantalla y usa esa misma dirección para las texturas de piso y techo.
También lo aplica a los archivos guardados sin nueva orientación publicada.
La vista y las texturas del modelo anterior conservan sus coordenadas, cotas
y muebles.

## Validación

- `cd web && npm test` y `npm run build`. El visor conserva las posiciones
  originales, proyecta una pared horizontal en planta y alinea las UV.
- `OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 backend/.venv/bin/python -m pytest -p no:cacheprovider -q backend/tests/test_shell.py backend/tests/test_structure_photos.py backend/tests/test_geometry.py backend/tests/test_colmap.py backend/tests/test_worker_colmap.py -k 'rectangular_preset or room_heading or projects_jpeg or polygon or snap or room_shape or align_walls'`.
  Las pruebas cubren el encuadre de la nube con las superficies, las cotas,
  los recintos irregulares, las fotos y la compatibilidad con `align_walls`.
- Chromium con `ScanIt/xtool/vista-estructura-fotos.html`: el escaneo
  `scan-824ea076033b` muestra Planta y conserva Fotos. Las UV de los acabados
  de piso y techo quedaron alineadas en el GLB exportado.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build --ipa`. Se generó
  el IPA con el selector y la vista de planta. Queda por validar un escaneo
  nuevo en iPhone físico. Las comprobaciones fueron locales, sin GPU física
  ni cambios en Cloudflare R2.
