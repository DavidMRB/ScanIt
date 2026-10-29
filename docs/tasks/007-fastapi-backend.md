# Task 007 — Crear FastAPI y JobStore

> **MVP-SCOPE §8:** sin `roomplan-result`; incluye `metric-reference`, `measurements` y `measurement-references`. La subida a Storage es de la Task 012.

## Specs
- 04-backend-processing.md
- 10-integration.md

## Tipo
**MVP / soporte**

## Objetivo

Crear la API base y la infraestructura mínima para ejecutar reconstrucciones como trabajos asíncronos.

## Implementar

- proyecto FastAPI;
- modelos Pydantic;
- creación/consulta de scans;
- ingestión por lotes de frames;
- endpoint de referencia métrica;
- endpoints de mediciones y referencias reales del MVP;
- creación de jobs;
- consulta de estado de jobs;
- worker separado;
- `JobStore` inicial sencillo, por ejemplo SQLite;
- registro de logs y errores.

## Endpoints conceptuales

- `POST /scans`
- `GET /scans/{id}`
- `POST /scans/{id}/frames`
- `PUT /scans/{id}/metric-reference`
- `POST /scans/{id}/process`
- `GET /scans/{id}/jobs/{jobId}`
- `GET /scans/{id}/measurements`
- `POST /scans/{id}/measurement-references`
- `GET /scans/{id}/models`

## Criterios

- Swagger/OpenAPI funciona.
- Una sesión puede crearse y consultarse.
- Una carga puede dividirse en lotes.
- Un job puede pasar por `QUEUED` y ser recogido por un worker.
- La API no queda bloqueada esperando COLMAP.
- Los estados `calibration_status` y `processing_status` son independientes;
  `publication_status` registra la publicación en Cloudflare R2.

## Implementación

Paquete `backend/scanit/`: `app.py` (rutas), `schemas.py` (Pydantic),
`store.py` (`JobStore` SQLite), `worker.py` (proceso separado), `statuses.py`
(estados y `derive_metric_status`), `config.py` (umbrales), `errors.py`
(`error_code`/`message`/`details`; 400 en datos inválidos, 404, 409).

Comportamiento definido aquí (no estaba especificado, confirmar):

- Frames: `multipart` con `metadata` (JSON `{"frames": [...]}` con el esquema
  de `capture-package.md`) y un JPEG por frame llamado `<frame_id>.jpg`; máximo
  20 por lote. Reenviar un frame idéntico es idempotente (`already_received`);
  mismo `frame_id` con otro contenido → 409 `FRAME_CONFLICT`. La reanudación
  usa `received_frame_ids` de `GET /scans/{id}`.
- `PUT metric-reference`: `{decision, board?, known_dimensions?}`; `defer` →
  `calibration_status=UNCALIBRATED`; `use` → sigue `PENDING_REFERENCE` hasta
  006b/006c. `scale_source` permanece `unscaled`.
- `process` exige decisión de referencia registrada y ≥ 10 frames
  (configurable); tras un job activo o completado el escaneo queda bloqueado
  (409 `SCAN_LOCKED`); un job `FAILED` permite reintentar.
- `measurement-references` guarda `m_real` sin calcular error (Task 010) y no
  exige que la medición exista (spec 06: `M_real` antes del error).
- `publication_status`: `NOT_PUBLISHED`/`PUBLISHED`/`FAILED` (la Task 012 puede
  ampliarlo).
- El worker usa un pipeline que falla con `PIPELINE_NOT_IMPLEMENTED` hasta las
  Tasks 008–011; al arrancar marca como `WORKER_INTERRUPTED` los jobs activos
  huérfanos (supone un único worker).

## Validación

```bash
cd backend && source .venv/bin/activate && pip install -r requirements.txt
python -m pytest                       # 28 tests
uvicorn scanit.app:create_app --factory --host <IP-LAN> --port 8000
python -m scanit.worker                # otra terminal
```

Verificado por el agente (WSL, Python 3.14): 28 tests pasan y una prueba
manual con API y worker en procesos separados (scan → referencia → 10 frames →
job `QUEUED` → recogido por el worker → `FAILED` con
`PIPELINE_NOT_IMPLEMENTED`; la API respondió durante todo el proceso).
No verificado: acceso desde el iPhone por la IP de la LAN (firewall de
Windows/ATS) ni cargas grandes reales.
