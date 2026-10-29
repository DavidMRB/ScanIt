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
- almacenamiento remoto (Cloudflare R2);
- visor 3D;
- detección ArUco en iOS.

## Criterios

- La cámara funciona en iPhone 14.
- Se reciben múltiples `ARFrame`.
- Cada frame candidato puede asociarse a pose e intrínsecos.
- El almacenamiento temporal no bloquea la sesión AR.

## Implementación

- `ARCapture/ARFrameCapture.swift`: única `ARSession`, permiso de cámara
  (`AVCaptureDevice` solo para el permiso), recepción de `ARFrame` en una cola
  propia, codificación JPEG en otra cola con tope de trabajos simultáneos y
  `ARPreviewView` (`ARSCNView`) sobre la misma sesión.
- `ARCapture/CandidateFrameStore.swift`: almacén temporal en
  `temporaryDirectory`; cada imagen se nombra con el `frameID` de sus
  metadatos y solo se registra el candidato cuando imagen y metadatos existen.
- `ARCapture/ARCapture.swift`: `CapturedFrameMetadata` (añade `orientation`),
  `CandidateFrame`, `CaptureConfiguration` (intervalo, calidad JPEG, tope de
  escrituras y de candidatos: ajustables) y `CaptureError`.
- `ContentView.swift`: panel de depuración temporal con contadores; la UX
  guiada es la Task 005.

Decisiones tomadas por defecto (confirmar si no convienen): candidatos en JPEG
(coherente con `capture-package.md`), un candidato cada 0,2 s, matrices en
column-major sin conversión de ejes, `orientation` fijo `landscape_right`
(orientación nativa de `capturedImage`).

## Validación

Comandos (WSL, en `ScanIt/`):

```bash
xtool dev build        # debe compilar sin errores
xtool dev              # compila e instala en el iPhone 14
```

Resultado esperado en el iPhone: se pide permiso de cámara; al pulsar
"Iniciar captura" se ve el preview, `frames` crece ~60/s, `candidatos` ~5/s,
`tracking` pasa a `normal` y `descartados` se mantiene en 0.

No verificado por el agente: el toolchain Swift no está disponible
(`xtool dev build` falla con "Failed to obtain Swift version"), por lo que el
código **no se ha compilado** ni probado en iPhone. Pendiente de revisar en la
primera compilación: concurrencia estricta de Swift 6 (`nonisolated(unsafe)`
sobre el `CVPixelBuffer`) y que `ARSCNView` conserve el delegate de la sesión.
