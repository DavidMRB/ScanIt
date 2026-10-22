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
  `publication_status` registra la publicación en Firebase Storage.
