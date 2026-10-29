# Spec 10 — Integración

## Objetivo
Definir el flujo extremo a extremo del MVP para un iPhone 14 sin LiDAR.

## Camino principal actual — sin LiDAR
```text
iPhone 14
 ↓
Cámara + ARKit
 ↓
Captura guiada
 ↓
Frames aceptados
 ↓
FastAPI
 ↓
COLMAP
 ↓
Open3D
 ↓
Escala/calibración
 ↓
Mediciones
 ↓
GLB
 ↓
Cloudflare R2 (URLs prefirmadas)
 ↙      ↘
Web    iPhone
```

RoomPlan, USDZ y RealityKit nativo quedan documentados para fase 2.

## Regla
La capa de resultados se define mediante `docs/contracts/spatial-result.md` y
no depende del visor.

## Reproducibilidad
Deben conservarse localmente los frames y metadatos de fotogrametría,
calibración, parámetros de procesamiento y referencias reales. Cloudflare R2
solo publica el GLB y `result.json` finales.
