# Task 006b — Detección ArUco y comprobación previa

> Parte de la Task 006. Requiere 006a y la API base de la Task 007.

## Implementar

- detección ArUco con OpenCV en un subconjunto de frames;
- asociación de observaciones con `frame_id`, timestamp y pose;
- validación de número de observaciones y ángulos;
- endpoint `/scans/{scan_id}/metric-reference/check`;
- cliente iOS para mostrar si la referencia aparece suficientemente.

## Resultado

La respuesta debe indicar si se puede cerrar el escaneo, las observaciones
encontradas y las razones explícitas cuando no sea suficiente.
