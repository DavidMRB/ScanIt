# Task 012b — Migración de Firebase Storage a Cloudflare R2

> Sustituye a la implementación de la Task 012. Debe estar terminada antes de la 013.

## Contexto

La intención original era usar Cloudflare R2, pero la Task 012 se implementó
contra Firebase Storage. Como el acoplamiento estaba aislado detrás de
`StorageBackend` y solo se había probado con un Firebase simulado, se migró.

> **Decisión:** ScanIt utiliza Cloudflare R2 como object storage. El bucket es
> privado y los artefactos se sirven al visor mediante URLs prefirmadas generadas
> bajo demanda.

## Qué estaba acoplado a Firebase

Código: `publication.py` (`GcsStorage`, tokens `firebaseStorageDownloadTokens`,
URLs de `firebasestorage.googleapis.com`, validación de la cuenta de servicio),
`config.py` (`firebase_*`), `store.py` (tabla `publications` con tokens y URLs),
`app.py`/`worker.py` (URLs en `GET /models`, mensajes), `export.py`
(`storage_path`, `model.path`, `url`), `requirements.txt` y `firebase/`
(reglas, CORS). Documentos: `CLAUDE.md`, `MVP-SCOPE.md`, specs 00, 04, 08 y 10,
tasks 003, 006d, 007, 011, 012 y 016, `contracts/storage-and-result.md`,
`development-environment.md` y `web/README.md`.

## Implementación

- `R2Storage(StorageBackend)` en `backend/scanit/publication.py`, sobre la API
  S3 de R2 con `boto3`: región `auto`, SigV4, direccionamiento por ruta,
  reintentos y `request_checksum_calculation="when_required"` (R2 no admite las
  sumas de verificación que boto3 añade por defecto).
- `StorageBackend`: `upload(key, local_path, content_type)`, `verify(key,
  size_bytes)` y `presigned_get_url(key, expires_in)`. El proveedor sigue siendo
  reemplazable.
- Eliminadas la dependencia de `google-cloud-storage`, los tokens de descarga,
  las URLs almacenadas, la carpeta `firebase/` y la validación de archivo de
  credenciales. Los secretos llegan solo por variables de entorno y `Settings` no
  los imprime (`repr=False`).
- **Publicación** (`publish_job`): 1) sube `model.glb` y lo verifica con
  `head_object` (existe y su tamaño coincide); 2) sube `result.json` con
  `publication_status = PUBLISHED`; 3) lo verifica; 4) solo entonces el escaneo
  pasa a `PUBLISHED`. Ante cualquier fallo queda `FAILED` con el error registrado,
  la copia local de `result.json` intacta y reintento posible
  (`python -m scanit.publication publish <scan_id>`). Nunca se sube `result.json`
  si el GLB falló. Limitación: si la verificación de `result.json` falla después de
  subirlo, el objeto remoto queda con `PUBLISHED` mientras el backend marca
  `FAILED` hasta el reintento, que lo sobrescribe.
- **URLs prefirmadas** (`with_presigned_urls`): `generate_presigned_url
  ("get_object")`, SigV4, solo `GET` de un objeto, con vigencia
  `SCANIT_PRESIGNED_URL_TTL_SECONDS` (por defecto 900 s; máximo 7 días). Se
  generan en cada `GET /models`; no se guardan ni en `result.json`, ni en la base
  de datos ni en el log. La clave secreta nunca viaja en la URL.
- **Bucket privado**: el código no configura ACL, política ni acceso público, y
  una prueba lo comprueba. Hay que mantener desactivados `r2.dev` y los dominios
  personalizados en el panel de Cloudflare.
- **CORS** (`python -m scanit.publication cors`): `put_bucket_cors` con solo
  `GET`/`HEAD` para `SCANIT_VIEWER_ORIGINS`; rechaza una lista vacía y cualquier
  `*`. Ejemplo del formato en `r2/cors.example.json`.
- **Sin R2 configurado** (ninguna variable `SCANIT_R2_*`) la publicación queda
  desactivada, el escaneo sigue `NOT_PUBLISHED` y el log del job lo dice. Con
  configuración parcial, la API, el worker y la CLI fallan al arrancar con
  `R2_CONFIG_INCOMPLETE`, nombrando las variables que faltan (no sus valores).
- Los mensajes de error se sanean (`describe_error`): sin URLs ni identificador de
  cuenta.
- `store.py`: la tabla `publications` ya no guarda tokens ni URLs. Una base de
  desarrollo con el esquema de la 012 se recrea (esa tabla no pudo contener
  publicaciones reales).

## Variables de entorno

| Variable | Contenido |
|---|---|
| `SCANIT_R2_BUCKET` | Nombre del bucket (privado) |
| `SCANIT_R2_ENDPOINT` | `https://<account_id>.r2.cloudflarestorage.com` (`https://` obligatorio) |
| `SCANIT_R2_ACCESS_KEY_ID` | Clave de acceso de un token de API de R2 |
| `SCANIT_R2_SECRET_ACCESS_KEY` | Secreto del token |
| `SCANIT_VIEWER_ORIGINS` | Orígenes del visor para CORS, separados por comas |
| `SCANIT_PRESIGNED_URL_TTL_SECONDS` | Opcional: vigencia de las URLs (900 por defecto) |

Los valores no se escriben en el repositorio; el `.gitignore` excluye `.env*` y
una prueba busca claves privadas y archivos `.env` en el repositorio.

## Contrato de artefactos

Cada artefacto de `GET /scans/{scan_id}/models` (y de `jobs.artifacts`):

```json
{
  "name": "model.glb",
  "kind": "model",
  "content_type": "model/gltf-binary",
  "local_path": "jobs/<job_id>/output/model.glb",
  "storage_key": "scans/<scan_id>/model.glb",
  "size_bytes": 1234567,
  "sha256": "..."
}
```

Cambios respecto a la 012: `storage_path` → `storage_key`; ya no hay `url`
almacenada. Si el escaneo está `PUBLISHED`, la **respuesta** de `GET /models`
añade `url` (prefirmada) y `url_expires_at` generados en esa petición. Con
`PUBLISHED` pero sin R2 configurado en el backend, responde `503
STORAGE_NOT_CONFIGURED`. `result.json` identifica el GLB con
`model.storage_key` (sin `path` ni `url`). El visor obtiene `storage_key` y una
URL fresca llamando a `GET /models`; cuando la URL caduque, vuelve a llamar.
El detalle está en `docs/contracts/storage-and-result.md`. El campo de tamaño se
llama `size_bytes` (no `size`) para dejar clara la unidad.

## Validación

### Fecha de creación del escaneo

- `backend/.venv/bin/python -m pytest -p no:cacheprovider -q backend/tests/test_publication.py -k r2_storage_never_makes`.
  Pasó la prueba del adaptador S3 con `Metadata.created-at`.
- Con una copia temporal de la base de datos y los artefactos de un escaneo
  guardado, se verificó la fecha original en `GET /models`, en el `result.json`
  regenerado y en los metadatos de ambos objetos de una publicación simulada.
  Queda por comprobar el metadato con un bucket R2 real. La prueba no ejecuta el
  pipeline de reconstrucción ni requiere iPhone o GPU.

```bash
cd backend && source .venv/bin/activate && python -m pytest
```

Resultado: 134 tests pasan (~105 s); `google-cloud-storage` y sus dependencias se
desinstalaron del entorno. Las pruebas usan el cliente real de `boto3` contra `moto` (API S3 emulada con el
endpoint de R2): subida, `head_object`, URL prefirmada descargable, CORS y que no
se toque ACL ni política; y un `FakeStorage` para la lógica de publicación. Cubren
orden y verificación, fallo del GLB o de `result.json` (no se publica), reintento,
`NOT_PUBLISHED` sin R2, `FAILED` con R2 configurado, configuración incompleta,
secretos y URLs ausentes de logs y errores, y republicación con `m_real`.

**Pendiente con Cloudflare real (en tu máquina):**

1. Crear el bucket (acceso público desactivado, sin `r2.dev` ni dominio) y un token
   de API de R2 con permisos de objeto (lectura y escritura) sobre ese bucket.
2. Definir las variables `SCANIT_R2_*` en tu shell, no en un archivo del repositorio.
3. `python -m scanit.publication cors` (el token necesita permiso para cambiar la
   configuración del bucket; si no, aplicar `r2/cors.example.json` desde el panel).
4. Completar un job real y comprobar `publication_status = PUBLISHED`.
5. `GET /scans/{id}/models` y descargar `url` con `curl`: debe responder 200; sin
   firma o con la URL caducada, 403; y el listado del bucket sin firma, denegado.
6. Comprobar el CORS desde el origen del visor (cabeceras
   `Access-Control-Allow-Origin` solo para los orígenes configurados) y con `Range`.
7. Confirmar que `request_checksum_calculation="when_required"` es suficiente con
   la versión de `boto3` instalada y que la subida multipart de GLB grandes
   funciona.
8. Revisar tarifa, capa gratuita y alertas de uso vigentes.
