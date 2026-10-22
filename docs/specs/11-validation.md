# Spec 11 — Validación

## Objetivo
Determinar experimentalmente la calidad de reconstrucción, la precisión de las mediciones y la repetibilidad de ScanIt.

## Prioridad
La primera validación corresponde al camino sin LiDAR:

```text
Cámara + ARKit → COLMAP → Open3D → escala → mediciones
```

RoomPlan se validará posteriormente como capacidad adicional.

## Validación de captura
Comprobar:
- que el recorrido guiado sea comprensible;
- que se obtengan frames suficientes;
- que exista solapamiento;
- que la pérdida de tracking sea detectada;
- que la cobertura heurística no produzca falsos positivos frecuentes.

## Validación de calibración
Comprobar:
- detección de ArUco;
- repetibilidad;
- consistencia de escala;
- sensibilidad a distancia y orientación;
- efecto de errores de impresión/colocación.

## Validación de mediciones
Comparar contra medidas reales conocidas.

Registrar:
- `M_real`;
- `M_scan`;
- error absoluto;
- error porcentual;
- estado de calibración;
- condiciones del escaneo.

## Repetibilidad
El mismo espacio debe escanearse varias veces para observar variación.

## Criterios cuantitativos
Los umbrales de aceptación no deben inventarse en la arquitectura. Deben definirse después de obtener resultados iniciales y establecerse como requisitos configurables.

Como mínimo, la validación deberá permitir determinar:
- porcentaje de sesiones completadas correctamente;
- tasa de reconstrucciones válidas;
- error absoluto medio;
- error porcentual medio;
- dispersión entre repeticiones;
- tiempo de procesamiento.

## RoomPlan
Cuando se disponga de hardware compatible:
- repetir el protocolo con RoomPlan;
- comparar resultados;
- registrar ventajas y limitaciones;
- decidir qué camino utilizar en cada capacidad sin cambiar la capa de resultados.
