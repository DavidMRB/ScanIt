# Task 006 — Índice de referencia métrica ArUco

Esta task es un índice. No implementar directamente este archivo.

La referencia métrica del MVP está dividida en:

1. [006a](./006a-ios-calibration-reference.md): flujo iOS e instrucciones.
2. [006b](./006b-aruco-precheck.md): detección y comprobación previa.
3. [006c](./006c-scale-and-metric-status.md): escala y estado métrico.
4. [006d](./006d-ios-upload-and-processing.md): cierre iOS, subida y
   seguimiento del job.

## Specs
- 03-metric-calibration.md
- 06-measurement-and-error.md
- 11-validation.md

## Tipo
**MVP / medición sin LiDAR**

## Objetivo

Incorporar una referencia física que forme parte del dataset del escaneo y permita estimar la escala de esa reconstrucción.

Las cuatro subtasks comparten estas reglas: la escala pertenece al escaneo,
ArUco se detecta en backend y posponer la referencia no bloquea la captura.
