# Task 016f — Mis escaneos en iOS

## Contrato

Al aceptar un job, se guarda en Application Support una ficha local con el
código de escaneo, el origen del servidor, el job, la fecha, el nombre
editable y los estados de procesamiento y publicación. La ficha conserva
su nombre si se reintenta el mismo escaneo en el mismo servidor.

Mis escaneos enumera las fichas registradas por la app en este dispositivo.
La biblioteca se muestra en la pantalla principal con una cabecera fija. Su
botón «Atrás» llama directamente a la acción que restaura Inicio. Los modelos
se siguen abriendo a pantalla completa sobre la biblioteca.
La lista y la portada se pueden consultar sin red. Al entrar o deslizar
para actualizar se consultan los escaneos pendientes en sus servidores.
El estado de procesamiento y el de publicación se conservan por separado.
Al abrir un modelo publicado, el visor solicita URLs prefirmadas nuevas
al servidor de la ficha.

Primero se guarda como portada un JPEG reducido de la captura. El visor
abierto desde el resultado inmediato omite la captura del lienzo para
reducir el trabajo de WebGL durante la apertura. Desde Mis escaneos, el
puente puede solicitar un JPEG del lienzo de 384 px como máximo si la
ficha aún no tiene miniatura del modelo. Si el proceso de contenido de
WebKit termina, el visor muestra un error y permite reintentar sin pedir
miniatura. El JSON del historial y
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

### Apertura del resultado recién procesado

- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build --ipa`: compilación
  correcta y generación del IPA de desarrollo en `ScanIt/xtool/ScanIt.ipa`
  desde la raíz del repositorio.
- En un iPhone con esa compilación, abrir «Ver modelo 3D» desde Resultado.
  El modelo debe abrir y conservar la foto de captura como portada. Abrir
  también el mismo modelo desde «Mis escaneos». Si WebKit notifica el cierre
  de su proceso, la pantalla debe ofrecer «Reintentar».
- Pendiente reproducir el cierre y confirmar la corrección en un iPhone
  físico. Esta compilación no usó GPU de reconstrucción ni Cloudflare R2.

### Corrección a partir del informe de iOS

El informe del 2 de diciembre localizó el cierre en la conversión de
`URLRequest` desde Objective-C, dentro de la política de navegación de
WebKit. En la primera navegación, el marco de origen puede no tener
una solicitud. La política decide las navegaciones por su destino y
las exportaciones por la URL actual del visor y el marco principal.
La confirmación de guardado usa también la URL actual del visor.

- `git diff --check` en el visor y esta tarea debe terminar sin errores.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build --ipa` debe
  generar el IPA. En un iPhone físico queda comprobar ambas rutas de
  apertura, la exportación GLB y el guardado de acabados. Esta comprobación
  de compilación no requiere GPU de reconstrucción ni R2.
