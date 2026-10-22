# Task 005 — Recorrido guiado y selección automática de frames

## Specs
- 02-capture-system.md
- 01-ios-application.md

## Tipo
**MVP / pipeline sin LiDAR**

## Objetivo

Crear la experiencia de captura guiada y seleccionar automáticamente frames útiles.

## Implementar en dos capas

### A. Control de calidad del frame

Evaluar, cuando sea posible:

- estado de tracking;
- desenfoque;
- exposición;
- velocidad de movimiento;
- orientación;
- estabilidad;
- resolución disponible.

### B. Cobertura y guía

Implementar heurísticas para:

- identificar etapa/zona del recorrido;
- evitar frames excesivamente redundantes;
- mantener separación espacial/temporal;
- detectar zonas probablemente insuficientes;
- indicar la siguiente pared/esquina;
- indicar cuándo puede finalizar.

El solapamiento visual completo no debe calcularse mediante matching COLMAP en el teléfono. Las heurísticas de poses pueden usarse como aproximación y COLMAP hará la validación posterior.

## Criterios

- El usuario no toma fotos manualmente.
- La aplicación guía al usuario por el espacio.
- Los frames aceptados tienen metadatos suficientes.
- Una captura claramente insuficiente puede detectarse antes del procesamiento.
- La heurística se registra para poder ajustarla posteriormente.

## Implementación

- `ARCapture/FrameQuality.swift`: varianza del Laplaciano (desenfoque) y
  luminancia media sobre una miniatura en grises.
- `CaptureGuidance/FrameSelector.swift`: capa A (tracking, resolución,
  velocidad lineal/angular entre frames, desenfoque, exposición) y capa B
  (separación respecto al último aceptado, cobertura por celdas, redundancia,
  insuficiencias y siguiente instrucción). Registra una entrada por frame en
  `selection-log.json` junto con la configuración usada.
- `CaptureGuidance/CaptureGuidance.swift`: `CaptureGuiding` ampliado con
  `canFinish` e `insufficiencies`; `CaptureGuidanceState` observable.
- `ARCapture/ARFrameCapture.swift`: la selección ocurre antes de escribir; solo
  los frames aceptados se guardan (con calidad y zona).
- `ScanSession.requiresHeight` (por defecto `true`): el techo es requisito.
- Umbrales en `SelectionConfiguration` (`ARCapture.swift`); son valores
  iniciales **sin calibrar**.

Heurística de zonas (confirmada): el yaw de la dirección de la cámara se divide
en `yawSectorCount` sectores (8); pitch ≥ 35° = techo, ≤ −35° = suelo. Supone
que el usuario gira sobre sí mismo/cerca del centro; una celda se da por
cubierta con 3 frames aceptados. `approachCorner` no se emite (las esquinas no
se infieren con poses). Se puede terminar cuando hay ≥ 30 frames, todos los
sectores, suelo y (si `requiresHeight`) techo cubiertos.

## Validación

```bash
cd ScanIt && xtool dev build && xtool dev
```

Esperado en el iPhone: el texto de guía cambia según lo cubierto; moverse
rápido produce "Muévete lentamente"; tapar la cámara rechaza por
`underexposed`; al terminar una vuelta completa con suelo y techo aparece
"Cobertura suficiente"; un recorrido corto deja "Captura insuficiente" tras
pulsar terminar. `selection-log.json` queda en el directorio temporal de la
app (`scanit-candidates/<uuid>/`).

No verificado por el agente: no hay toolchain Swift, así que nada se ha
compilado ni probado, y no hay tests unitarios de `FrameSelector` (lógica pura,
buen candidato cuando exista toolchain). Los umbrales requieren ajuste con
capturas reales. Los frames no pasan aún a la subida (Task 006d).
