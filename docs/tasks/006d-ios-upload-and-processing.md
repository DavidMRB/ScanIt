# Task 006d — Cierre iOS, subida y seguimiento del job

> Task MVP. Requiere 003, 005, 006a y la API de 007.

## Objetivo

Completar desde iOS el flujo entre el final de la captura y la consulta del
resultado, sin ejecutar procesamiento pesado dentro de la app.

## Implementar

- revisión local de frames aceptados;
- comprobación previa de la referencia mediante 006b;
- subida reanudable por lotes;
- creación del job mediante `POST /scans/{scan_id}/process`;
- consulta periódica del job;
- presentación de errores explícitos;
- carga de `model.glb` y `result.json` cuando estén publicados.

## No implementar

- procesamiento COLMAP/Open3D en iOS;
- credenciales de Firebase;
- RoomPlan, USDZ o RealityKit nativo.

## Criterios

- El usuario no debe tomar fotografías manualmente.
- Un fallo de red permite reanudar la subida sin duplicar frames.
- La UI distingue captura, procesamiento y publicación.
- Un resultado sin escala validada no se presenta como validado.
