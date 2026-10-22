# Spec 08 — Firebase Storage

> **Estado:** MVP parcial. Firestore, autenticación, frames en Storage y
> despliegue en la nube quedan fuera del MVP.

## Objetivo

Publicar los artefactos finales de un job completado para que la app iOS y el
visor web puedan cargarlos desde Firebase Storage.

## Artefactos del MVP

```text
scans/{scan_id}/model.glb
scans/{scan_id}/result.json
```

El backend local conserva el `JobStore`, frames, metadatos y artefactos de
procesamiento en SQLite y disco local. Firebase no sustituye al `JobStore`.

## `result.json`

El esquema está definido en
[`docs/contracts/storage-and-result.md`](../contracts/storage-and-result.md).
Debe conservar como mínimo:

- `scan_id`;
- `capture_method`;
- `scale_source`;
- `calibration_status`;
- `processing_status`;
- `publication_status`;
- `metric_status`;
- mediciones y errores;
- `spatial_result`;
- referencia al GLB.

## Acceso y seguridad

- La cuenta de servicio existe únicamente en el backend y fuera del
  repositorio.
- La app iOS y el visor web no contienen credenciales administrativas.
- La escritura la realiza el backend al terminar el job.
- La lectura del visor usa URLs de Storage.
- El bucket se configura con CORS para el origen del visor.
- No se publican enlaces de escaneos reales.

Firestore y el almacenamiento remoto de frames o artefactos intermedios se
podrán definir en una fase posterior.
