# Task 003 — Implementar captura con ARSession

## Specs
- 01-ios-application.md
- 02-capture-system.md
- 00-system-architecture.md

## Tipo
**MVP / pipeline sin LiDAR**

## Objetivo

Construir la captura continua del camino fotogramétrico usando una única `ARSession` como fuente de imagen y tracking.

## Implementar

- permisos de cámara;
- configuración y ejecución de `ARSession`;
- preview basado en la sesión AR;
- recepción de `ARFrame`;
- extracción de `capturedImage`;
- timestamp;
- `camera.transform`;
- `camera.intrinsics`;
- resolución/orientación;
- estado de tracking;
- almacenamiento temporal de frames candidatos;
- asociación inequívoca entre imagen y metadatos.

## Regla

No crear una `AVCaptureSession` paralela para capturar las mismas imágenes.

ARKit debe ser la fuente de verdad del frame fotogramétrico.

## No implementar todavía

- COLMAP;
- Open3D;
- Firebase;
- visor 3D;
- detección ArUco en iOS.

## Criterios

- La cámara funciona en iPhone 14.
- Se reciben múltiples `ARFrame`.
- Cada frame candidato puede asociarse a pose e intrínsecos.
- El almacenamiento temporal no bloquea la sesión AR.
