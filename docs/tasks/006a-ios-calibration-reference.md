# Task 006a — Flujo iOS de referencia métrica

> Parte de la Task 006. Esta task sí pertenece al MVP.

## Implementar

- instrucciones para imprimir y colocar la Calibration Board;
- flujo “Usar referencia” / “Hacerlo después”;
- estado local de la preferencia;
- aviso fijo para capturar la referencia durante el recorrido;
- confirmación previa delegada al endpoint de 006b.

## No implementar

- detección ArUco en iOS;
- escala reutilizable entre escaneos;
- RoomPlan.

## Implementación

Decisiones cerradas por el usuario: ArUco (no ChArUco), diccionario
`DICT_4X4_50`, referencia específica de cada escaneo, detección y escala en el
backend con OpenCV.

- `MetricReference/MetricReference.swift`: `CalibrationBoardDefinition`
  (`scanit-v1`, ArUco, `DICT_4X4_50`, IDs 0 y 1), `KnownBoardDimensions`,
  `ReferenceConfiguration` (rangos y valores por defecto ajustables) y el
  estado local `MetricReference` (decisión, medidas, `isReadyToCapture`),
  con errores explícitos si las medidas están fuera de rango.
- `MetricReference/MetricReferenceView.swift`: instrucciones de impresión y
  colocación, medidas reales en cm, "Usar referencia" / "Hacerlo después"
  (con advertencia de que no escala retroactivamente) y
  `ReferenceCaptureNotice`, el aviso fijo durante el recorrido.
- `ContentView.swift`: conecta las fases `start → metricReference →
  guidedCapture`.

Supuestos a confirmar (no estaban especificados): dos marcadores (IDs 0 y 1);
el usuario mide el lado impreso y la distancia entre centros (valores por
defecto 10 cm y 100 cm, rangos 3–50 cm y 30–500 cm); el estado vive solo en
memoria durante el escaneo, sin persistir entre escaneos; los nombres JSON de
las medidas (`printed_marker_side_m`, `marker_separation_m`) son provisionales
hasta el `PUT /metric-reference` de la Task 007.

## Validación

```bash
cd ScanIt && xtool dev build && xtool dev
```

Esperado en el iPhone: "Nuevo escaneo" abre la pantalla de referencia; medidas
fuera de rango o no numéricas muestran un error; "Usar referencia" con medidas
válidas y "Hacerlo después" pasan a la captura con su aviso correspondiente.

No verificado: no hay toolchain Swift (nada compilado ni probado en iPhone).
Pendientes fuera de esta task: la hoja imprimible de los marcadores (requiere
generarla con OpenCV en el backend), el envío al backend (007) y la
confirmación previa (006b).
