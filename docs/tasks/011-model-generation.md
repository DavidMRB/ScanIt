# Task 011 — Generar modelos GLB

> **MVP-SCOPE §8:** solo GLB, sin USDZ; se genera junto con `result.json`.

## Specs
- 07-3d-models.md
- 05-3d-reconstruction.md

## Tipo
**MVP / pipeline común**

## Objetivo
Generar modelos distribuibles a partir de la representación espacial común.

## Implementar
- adaptación de geometría;
- GLB/glTF para web;
- paquete de resultado para web y para el visor `WKWebView`;
- preservación de escala/orientación;
- normalización de unidades;
- metadatos de origen;
- estado métrico.

## Restricción

USDZ y RealityKit nativo están fuera del MVP. En iOS se utilizará el visor
Three.js dentro de `WKWebView`.

## Criterios

- El modelo fotogramétrico puede abrirse en web.
- El mismo GLB puede cargarse en el visor web y en `WKWebView`.
- Se preservan unidades, orientación y fuente de escala.
- RoomPlan podrá utilizar el mismo adaptador en fase 2; no se implementa en
  esta task.
