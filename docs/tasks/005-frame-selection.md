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
