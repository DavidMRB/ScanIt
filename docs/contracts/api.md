# Contrato de API del MVP

Base local configurable mediante `SCANIT_API_BASE_URL`.

| Método | Ruta | Propósito |
|---|---|---|
| POST | `/scans` | Crear un escaneo |
| GET | `/scans/{scan_id}` | Consultar un escaneo |
| POST | `/scans/{scan_id}/frames` | Subir un lote de frames |
| PUT | `/scans/{scan_id}/metric-reference` | Registrar la configuración de referencia o posponerla |
| POST | `/scans/{scan_id}/metric-reference/check` | Comprobar la referencia antes de cerrar |
| POST | `/scans/{scan_id}/process` | Crear un job asíncrono |
| GET | `/scans/{scan_id}/jobs/{job_id}` | Consultar el job |
| GET | `/scans/{scan_id}/measurements` | Obtener mediciones |
| POST | `/scans/{scan_id}/measurement-references` | Registrar `m_real` |
| GET | `/scans/{scan_id}/models` | Obtener artefactos finales |

`PUT /metric-reference` registra la decisión del usuario (`use_reference` o
`defer_reference`) y, si corresponde, las dimensiones conocidas de la board.
`POST /metric-reference/check` analiza un subconjunto de frames y no cambia
por sí solo la escala.

El campo JSON de una referencia física es `m_real`; `M_real` es solo la
notación matemática usada en la documentación.

La especificación OpenAPI generada por FastAPI será la fuente ejecutable de
tipos y validaciones. Las rutas no incluidas en esta tabla no forman parte del
MVP.

Errores: JSON con `error_code`, `message` y, cuando corresponda, `details`.
Usar `400` para datos inválidos, `404` para recursos inexistentes, `409` para
conflictos de estado y `500` solo para errores no recuperables.
