# Spec 03 — Referencia métrica y escala

## Objetivo

Definir cómo ScanIt obtiene una referencia física para convertir una reconstrucción fotogramétrica concreta a escala métrica y cómo comunica el estado de validación de las mediciones.

## Distinción importante

Esta especificación **no define una calibración de cámara reutilizable entre escaneos**.

La escala fotogramétrica pertenece a cada reconstrucción. Una board conocida en una sesión anterior puede conservar su definición, pero no puede reutilizarse como escala de un escaneo nuevo si no aparece en las imágenes de ese nuevo escaneo.

Los intrínsecos y parámetros de cámara asociados a ARKit se almacenan por frame y forman parte de los metadatos de captura.

## Referencia física por escaneo

ScanIt utilizará una **ScanIt Calibration Board** con dimensiones y geometría conocidas.

Flujo:

```text
Preparar referencia
        ↓
Imprimir Calibration Board
        ↓
Colocarla en la habitación
        ↓
Iniciar recorrido
        ↓
Capturar imágenes donde aparezca la board
        ↓
Continuar recorrido por la habitación
        ↓
Backend detecta ArUco
        ↓
Estima referencia / escala
        ↓
Valida consistencia
```

La board debe formar parte del dataset del escaneo que se quiere escalar.

## Opción “Hacerlo después”

El usuario puede elegir **“Hacerlo después”**.

En ese caso:

- el escaneo puede continuar;
- el modelo 3D puede generarse;
- puede existir una escala provisional basada en ARKit si se implementa y valida;
- las mediciones deben mostrarse como aproximadas/no validadas;
- la UI debe advertir que colocar la board después de terminado el escaneo no escala retroactivamente el modelo.

Para validar ese escaneo posteriormente sería necesario disponer de una referencia que ya estuviera presente en las imágenes o repetir la captura con la referencia.

## Detección

La detección de ArUco se realizará inicialmente en el **backend** usando OpenCV.

El cliente iOS no necesita integrar OpenCV para esta función en el MVP.

Por observación se conservarán:

- `board_id`;
- IDs de marcadores;
- esquinas;
- timestamp/frame;
- pose de cámara asociada;
- calidad de observación;
- geometría conocida;
- errores de reproyección cuando se calculen.

## Escala

Conceptualmente:

```text
Observaciones ArUco
        ↓
Estimación de referencia 3D
        ↓
Comparación con dimensiones conocidas
        ↓
Factor de escala del modelo COLMAP
        ↓
Validación de consistencia
```

El algoritmo exacto se determinará durante implementación y validación.

## Varias referencias

La arquitectura permite:

- una board principal;
- varias boards;
- referencias separadas espacialmente.

Varias referencias pueden ser preferibles cuando la habitación es grande respecto al tamaño de la board, pero no se debe asumir que mejoran la precisión hasta medirlo.

## Fuente de escala

El resultado debe registrar explícitamente:

```text
aruco_scan
arkit_estimated
unscaled
roomplan_native
```

## Estado

Una referencia detectada no equivale automáticamente a una medición validada.

Estados conceptuales:

```text
PENDING_REFERENCE
REFERENCE_DETECTED
VALIDATED
UNCALIBRATED
INVALID
```

Los criterios que permiten pasar a `VALIDATED` deben provenir del protocolo experimental.

## Resultado conceptual

```json
{
  "method": "aruco_scan",
  "status": "validated",
  "scale_source": "aruco_scan",
  "board_id": "scanit-v1",
  "observations": 12,
  "quality": "high"
}
```

Los valores son ilustrativos.

## Reglas

- ArUco no garantiza por sí solo precisión absoluta.
- La escala se registra por resultado/escaneo.
- La definición de la board puede reutilizarse; la escala no.
- La ausencia de referencia no impide generar un modelo 3D.
- Las mediciones sin escala validada nunca deben presentarse como métricas validadas.
