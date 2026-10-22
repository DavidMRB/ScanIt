# Spec 01 — Aplicación iOS

## Objetivo
Construir la aplicación iOS de ScanIt para escanear habitaciones pequeñas mediante un recorrido guiado, capturar imágenes con ARKit, enviar los datos al backend y visualizar resultados 3D y mediciones.

## Tecnologías
- Swift
- SwiftUI
- ARKit / `ARSession`
- Three.js dentro de `WKWebView`
- URLSession/REST

## Responsabilidades
- solicitar permisos de cámara;
- mostrar preparación de referencia métrica;
- permitir posponer la referencia con advertencia;
- iniciar y finalizar sesiones AR;
- mostrar guía de recorrido;
- obtener imágenes desde `ARFrame.capturedImage`;
- conservar pose, intrínsecos y metadatos de ARKit por frame;
- revisar el resultado;
- enviar datos al backend;
- consultar estado del procesamiento;
- abrir la representación 3D;
- mostrar mediciones, error y estado métrico.

## Compatibilidad

El dispositivo objetivo inicial es un iPhone 14 estándar sin LiDAR. La app no debe depender de RoomPlan para funcionar.

RoomPlan no se invoca en el MVP. La detección de capacidades y el proveedor
RoomPlan quedan para fase 2.

La versión mínima del MVP es **iOS 17**. La disponibilidad de RoomPlan se comprobará por capability detection y no debe convertirse en un requisito del camino fotogramétrico.

## Captura

El camino fotogramétrico utiliza una única `ARSession` como fuente de cámara y tracking.

Cada frame aceptado debe conservar, como mínimo:

- `capturedImage`;
- timestamp;
- `camera.transform`;
- `camera.intrinsics`;
- orientación/resolución relevantes;
- estado de tracking;
- indicadores de calidad calculados por ScanIt.

No se debe crear una `AVCaptureSession` paralela para obtener las mismas imágenes.

## Estados de UX

```text
Inicio
  ↓
Referencia métrica opcional
  ↓
Captura guiada
  ↓
Revisión
  ↓
Carga
  ↓
Procesamiento
  ↓
Resultado
```

## Arquitectura interna

```text
SwiftUI
 ├── ScanSession
 ├── MetricReference
 ├── CaptureGuidance
 ├── ARCapture
 ├── Networking
 └── Viewer
```

La interfaz no debe depender directamente de COLMAP. Debe comunicarse con abstracciones de captura, procesamiento y resultados.

## Resultado

El resultado debe indicar al menos:

- método de captura;
- fuente de escala;
- estado métrico;
- mediciones disponibles;
- error cuando exista referencia real;
- calidad/confianza disponible;
- modelo 3D;
- advertencias y limitaciones.
