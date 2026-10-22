# Task 012 — Integrar Firebase

> **MVP-SCOPE §8:** solo Storage (GLB + `result.json`); sin Firestore ni frames. Incluye la subida al terminar el job.

## Specs
- 08-firebase.md
- 00-system-architecture.md

## Tipo
**MVP / persistencia**

## Objetivo
Subir los artefactos finales del MVP a Firebase Storage.

## Implementar
- Storage;
- rutas `scans/{scan_id}/model.glb` y `scans/{scan_id}/result.json`;
- subida desde el worker al completar el job;
- reglas de lectura y escritura;
- CORS del bucket;
- credenciales mediante variables de entorno.

## Criterios
- Un job completado publica `model.glb` y `result.json`.
- La app y el visor pueden recuperar ambos archivos.
- `result.json` conserva método, fuente de escala y estado métrico.
