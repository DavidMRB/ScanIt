# Spec 02 — Sistema de captura

## Objetivo
Capturar una habitación pequeña mediante un **recorrido guiado**, evitando que el usuario tenga que tomar fotografías manualmente una por una.

## Principio
La cámara funciona de forma continua. ScanIt indica al usuario qué zona debe enfocar y cómo moverse, mientras el sistema decide automáticamente qué frames aportan información útil.

La experiencia debe ser parecida a una captura guiada de documentos: el usuario sigue instrucciones y ScanIt controla la calidad de la captura.

## Camino sin LiDAR
```text
Cámara + ARKit
      ↓
Recorrido guiado
      ↓
Frames candidatos
      ↓
Evaluación de calidad y cobertura
      ↓
Frames aceptados
      ↓
COLMAP
```

## Camino RoomPlan
Cuando RoomPlan esté disponible:

```text
RoomCaptureSession
      ↓
Guía de recorrido
      ↓
CapturedRoom
      ↓
Resultado espacial común
```

## Guía de usuario
La aplicación puede indicar:

- enfoca la pared actual;
- muévete lentamente hacia un lado;
- acércate a la esquina;
- gira hacia la siguiente pared;
- cubre el suelo;
- cubre el techo cuando sea necesario;
- vuelve a una zona que presente cobertura insuficiente.

Las instrucciones concretas serán dinámicas según la información disponible.

## Selección automática de frames
En el camino sin LiDAR se evaluarán, cuando sea posible:

- desenfoque;
- exposición;
- estabilidad;
- velocidad de movimiento;
- orientación;
- calidad del tracking;
- solapamiento visual;
- distancia temporal/espacial respecto a frames aceptados;
- zona de cobertura.

El usuario no debe seleccionar individualmente los frames.

## Datos por frame aceptado
- identificador;
- timestamp;
- imagen;
- pose ARKit;
- orientación;
- intrínsecos disponibles;
- indicadores de calidad;
- estado de aceptación;
- zona o etapa de captura.

## Cobertura
ScanIt utilizará una heurística de cobertura para decidir cuándo una sesión tiene información suficiente. La heurística no se considerará una medición física de cobertura hasta que sea validada.

La prioridad es conectar paredes y esquinas mediante solapamiento suficiente.

## Finalización
Una sesión podrá finalizar cuando:
- las zonas necesarias tengan cobertura suficiente;
- el tracking sea aceptable;
- exista un conjunto mínimo de frames válidos para reconstrucción;
- no haya una incidencia crítica pendiente.

Si falta información, ScanIt deberá indicarlo al usuario antes de terminar.
