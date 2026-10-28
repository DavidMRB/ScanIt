# Spec 04 — Backend y procesamiento

## Objetivo

Proporcionar una API REST y un sistema de trabajos asíncronos que gestionen
sesiones, ingestión de capturas, referencia métrica, reconstrucción
fotogramétrica, mediciones, modelos y resultados del MVP.

## Tecnología

- Python
- FastAPI
- OpenCV + ArUco
- COLMAP
- Open3D
- Cloudflare R2 (bucket privado, API S3-compatible) para los artefactos finales

## Flujo sin LiDAR

```text
Frames + pose + intrínsecos
        ↓
Validación de ingestión
        ↓
Detección ArUco en backend
        ↓
Job de reconstrucción
        ↓
COLMAP SfM
        ↓
COLMAP MVS si recursos disponibles
        ↓
Open3D
        ↓
Escala / alineación
        ↓
Planos + dimensiones
        ↓
Mediciones
        ↓
Error
        ↓
GLB
```

RoomPlan queda fuera del MVP. Esta spec podrá ampliarse en fase 2 sin cambiar
los contratos de resultado.

## Estados independientes

### `calibration_status`

```text
NOT_REQUIRED
PENDING_REFERENCE
REFERENCE_DETECTED
VALIDATED
UNCALIBRATED
INVALID
```

### `processing_status`

```text
QUEUED
RECONSTRUCTING
SCALING
MEASURING
CONVERTING
COMPLETED
FAILED
```

Los estados `CREATED`, `CAPTURING`, `REVIEWING` y `UPLOADING` pertenecen a la
interfaz iOS y no se almacenan como `processing_status` del worker. La
publicación final se registra con `publication_status`.

## Jobs

Los procesos de COLMAP/Open3D no deben ejecutarse como una petición HTTP síncrona de larga duración.

```text
POST /scans/{id}/process
        ↓
JobStore
        ↓
QUEUED
        ↓
Worker
        ↓
procesamiento
        ↓
COMPLETED / FAILED
```

Para el desarrollo local, `JobStore` se implementa con SQLite y los archivos de
procesamiento permanecen en disco local. Cloudflare R2 solo recibe el GLB y
`result.json` finales.

Cada job debe registrar:

- scan_id;
- estado;
- fecha de inicio/fin;
- etapa actual;
- parámetros;
- stdout/stderr relevantes;
- error si existe;
- artefactos producidos.

## Ingestión de frames

La API debe soportar cargas grandes sin obligar a mantener toda la sesión en memoria.

El diseño inicial debe permitir:

- lotes de frames;
- reintentos;
- identificación única por frame;
- metadatos separados de la imagen;
- detección de frames duplicados;
- reanudación de una carga interrumpida.

## API conceptual

- `POST /scans`
- `GET /scans/{id}`
- `POST /scans/{id}/frames`
- `PUT /scans/{id}/metric-reference`
- `POST /scans/{id}/metric-reference/check`
- `POST /scans/{id}/process`
- `GET /scans/{id}/jobs/{jobId}`
- `GET /scans/{id}/measurements`
- `POST /scans/{id}/measurement-references`
- `GET /scans/{id}/models`

Los nombres y cuerpos se definen en `docs/contracts/api.md` y no deben
modificarse sin actualizar ese contrato.

## Requisitos

El backend debe distinguir al menos:

- `capture_method = photogrammetry`;
- `scale_source`;
- `calibration_status`;
- `processing_status`;
- `publication_status`.

## GPU

El entorno actual dispone de una RTX 3050 Laptop GPU de 4 GB. COLMAP MVS debe tratarse como un proceso GPU-constrained.

El worker debe permitir configurar al menos:

- tamaño máximo de imagen para MVS;
- número de imágenes fuente;
- uso de consistencia geométrica;
- índice de GPU.

Si la memoria GPU no alcanza, el job debe reducir parámetros de forma controlada o fallar con un error explícito. No debe quedar bloqueado indefinidamente.

## Persistencia

Los artefactos de procesamiento y el resultado final deben quedar vinculados al `scan_id` y al `job_id`.
