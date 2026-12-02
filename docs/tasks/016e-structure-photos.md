# Task 016e — Fotografías sobre Estructura

## Contrato

En los modos `structure` y `both`, el backend proyecta fotos registradas por
COLMAP sobre las superficies planas observadas de `spatial_result`. Integra
una imagen con las texturas en `model.glb`. El visor compartido muestra
**Fotos** para alternar entre la proyección y los colores planos originales.
Los modelos anteriores y el modo `detail` siguen el contrato existente.

Los tramos sin cobertura usan el color plano. Las superficies inferidas se
dibujan con su color de estructura. Si hay mapas de profundidad, se excluyen
los píxeles en que muestran un objeto delante de la superficie. El modo
`structure` usa SfM y puede proyectar fotografías solo con las poses.

## Coordenadas

Se invierte la transformación documentada de Open3D a ScanIt, incluido el
rumbo si el job lo registra, para expresar los puntos en el mundo de COLMAP.
Se proyectan con la pose
mundo-a-cámara de COLMAP (convenio OpenCV, profundidad +Z) y los parámetros
PINHOLE de `poses.json`. Los JPEG conservan los ejes de imagen, con la fila
superior en v = 0. Las posiciones ScanIt/glTF, índices, normales y mediciones
se conservan. La proyección no corrige deformaciones de la reconstrucción.

La operación se ejecuta en CPU sobre los archivos locales. El GLB integra
la única imagen JPEG que necesita el visor para pintar la estructura.

## Validación

- `cd backend && .venv/bin/python -m pytest -p no:cacheprovider -q tests/test_structure_photos.py tests/test_export.py`:
  verifica el JPEG integrado, las coordenadas UV, la ocultación mediante mapas
  de profundidad y la compatibilidad del exportador existente.
- `cd web && npm test -- --configLoader runner`: 164 pruebas aprobadas.
  La compilación `npm run build -- --configLoader runner` terminó correctamente.
- Verificación en Chromium con el GLB de `scan-824ea076033b` servido por rutas
  de prueba: avisos y mediciones cargados, Fotos alterna los materiales y
  la capa Detalle sigue disponible. Se compararon posiciones e índices
  con el GLB original y coinciden byte por byte.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build`: compilación
  correcta con el visor empaquetado. Queda por probar en un iPhone físico
  y publicar un escaneo nuevo con fotos en R2. La proyección se probó en CPU.
