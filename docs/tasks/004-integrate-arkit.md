# Task 004 — Detección de capacidades y proveedor RoomPlan (fase 2)

> **MVP-SCOPE §8:** fase 2. No implementar en el MVP.

Todo el contenido de esta task queda fuera del orden de implementación del MVP.

## Specs
- 01-ios-application.md
- 00-system-architecture.md

## Tipo
**MVP / capacidad opcional**

## Objetivo

Separar la detección de capacidades del dispositivo del proveedor principal de captura fotogramétrica e incorporar RoomPlan solo cuando sea compatible.

## Implementar

- `CapabilityDetection`;
- comprobación de disponibilidad de RoomPlan en runtime;
- proveedor `RoomPlanCapture` aislado;
- inicialización de `RoomCaptureSession` únicamente cuando corresponda;
- almacenamiento de `CapturedRoom`;
- selección entre `photogrammetry` y `roomplan`;
- fallback seguro al camino ARSession cuando RoomPlan no esté disponible.

## Regla

El iPhone 14 estándar de desarrollo debe ejecutar correctamente el camino `photogrammetry` aunque RoomPlan no esté disponible.

## Criterios

- La aplicación no intenta ejecutar RoomPlan en hardware no compatible.
- El resultado de capability detection es determinista y trazable.
- `RoomPlanCapture` no acopla la UI al backend.
- El proveedor fotogramétrico continúa funcionando independientemente.
