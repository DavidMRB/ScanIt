# Spec 08 — Almacenamiento de artefactos (Cloudflare R2)

> **Estado:** MVP parcial. Firestore, autenticación, frames en el almacenamiento
> remoto y despliegue en la nube quedan fuera del MVP.
>
> **Decisión:** ScanIt utiliza Cloudflare R2 como object storage. El bucket es
> privado y los artefactos se sirven al visor mediante URLs prefirmadas generadas
> bajo demanda.

## Objetivo

Publicar los artefactos finales de un job completado para que la app iOS y el
visor web puedan cargarlos desde Cloudflare R2.

## Artefactos del MVP

```text
scans/{scan_id}/model.glb
scans/{scan_id}/result.json
```

El backend local conserva el `JobStore`, frames, metadatos y artefactos de
procesamiento en SQLite y disco local. R2 no sustituye al `JobStore`.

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
- referencia al GLB mediante su `storage_key` (nunca una URL, porque caducan).

## Acceso y seguridad

- API S3-compatible de R2 (`boto3`); bucket **privado**, sin acceso público
  (ni `r2.dev` ni dominio personalizado) y sin listado público.
- Las claves de acceso existen únicamente en el backend, por variables de entorno
  (`SCANIT_R2_*`), y fuera del repositorio.
- La app iOS y el visor web no contienen credenciales.
- La escritura la realiza el backend al terminar el job.
- La lectura usa URLs prefirmadas de solo lectura, con caducidad, generadas bajo
  demanda por `GET /scans/{scan_id}/models`. No se almacenan ni se registran.
- El bucket se configura con CORS (`GET`/`HEAD`) solo para los orígenes del visor.
- No se publican enlaces de escaneos reales.
- El proveedor queda detrás de la interfaz `StorageBackend` y es reemplazable.

Firestore y el almacenamiento remoto de frames o artefactos intermedios se
podrán definir en una fase posterior.
