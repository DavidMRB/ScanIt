# Task 016f — Mis escaneos en iOS

## Contrato

Al aceptar un job, se guarda en Application Support una ficha local con el
código de escaneo, el origen del servidor, el job, la fecha, el nombre
editable y los estados de procesamiento y publicación. La ficha conserva
su nombre si se reintenta el mismo escaneo en el mismo servidor.

Mis escaneos enumera las fichas registradas por la app en este dispositivo.
La lista y la portada se pueden consultar sin red. Al entrar o deslizar
para actualizar se consultan los escaneos pendientes en sus servidores.
El estado de procesamiento y el de publicación se conservan por separado.
Al abrir un modelo publicado, el visor solicita URLs prefirmadas nuevas
al servidor de la ficha.

Primero se guarda como portada un JPEG reducido de la captura. Cuando el
visor 3D abre el modelo por primera vez, entrega al código nativo un
JPEG del lienzo de 384 px como máximo. El puente lo solicita solo para
fichas pendientes de una miniatura del modelo. El JSON del historial y
las imágenes se escriben de forma atómica, cada uno en un archivo local.

## Validación

- `swiftc` compiló `ScanLibrary.swift`, `ViewerSource.swift` y un comprobador
  local. La prueba reabrió el JSON, conservó el nombre tras cambiar de job,
  distinguió el mismo código en dos servidores, ignoró un estado obsoleto
  y recuperó la miniatura del modelo tras volver a abrir la biblioteca.
- `cd web && npm test -- --configLoader runner`: 164 pruebas aprobadas.
  `npm run build -- --configLoader runner` generó el visor nuevo.
- Chromium con backend simulado y el GLB de prueba del cuarto recibió
  exactamente una miniatura renderizada de 384 × 244 a través del puente.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build`: compilación del
  paquete iOS correcta. Queda probar la biblioteca y el puente WebKit en un
  iPhone físico. Esta tarea reutiliza el flujo de R2 y no ejecuta COLMAP.
