# Task 006c — Escala y estado métrico

> Parte de la Task 006. Requiere 006b, COLMAP y el contrato de
> `docs/contracts/spatial-result.md`.

## Implementar

- estimación de escala vinculada al `scan_id`;
- `scale_source`;
- `calibration_status`;
- `metric_status`;
- validación de consistencia configurable;
- rechazo explícito de observaciones insuficientes.

## Regla

La escala nunca se reutiliza desde otro escaneo. Sin referencia válida, el
resultado debe ser `approximate` o `unscaled`, nunca `validated`.
