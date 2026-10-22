# Task 016 — Integración extremo a extremo

## Specs
- 10-integration.md
- 00-system-architecture.md
- 04-backend-processing.md

## Tipo
**MVP / pipeline principal sin LiDAR**

## Objetivo
Conectar el flujo completo del iPhone 14 desde captura guiada hasta resultado.

## Implementar
1. Crear sesión.
2. Ofrecer referencia métrica o “Hacerlo después”.
3. Capturar con una única `ARSession`.
4. Seleccionar frames.
5. Subir datos por lotes.
6. Crear job.
7. Ejecutar COLMAP.
8. Procesar con Open3D.
9. Aplicar escala cuando exista referencia válida.
10. Calcular planos y dimensiones.
11. Registrar referencias reales.
12. Calcular mediciones/error.
13. Generar modelos.
14. Publicar `model.glb` y `result.json` en Firebase Storage.
15. Visualizar en iPhone y web.

RoomPlan, Firestore, USDZ y RealityKit nativo quedan fuera de esta task y del
MVP.

## Criterios
- Un escaneo real del iPhone 14 funciona de extremo a extremo.
- El usuario no necesita tomar fotos manualmente.
- La API no permanece bloqueada durante COLMAP.
- El resultado indica método, fuente de escala y estado métrico.
