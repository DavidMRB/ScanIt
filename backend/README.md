# Backend de ScanIt

La API FastAPI recibe capturas y expone el estado y los resultados. Un worker separado procesa los trabajos con COLMAP, OpenCV y Open3D. SQLite registra el estado, las cotas y las ediciones. Los archivos se guardan en `backend/data/` por defecto y el bucket privado de Cloudflare R2 aloja el GLB y `result.json` para los visores.

## Preparar y arrancar

Desde la raíz del repositorio, en Ubuntu/WSL:

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
colmap -h
mkdir -p ~/.config/scanit
cp -n backend/r2.env.example ~/.config/scanit/r2.env
chmod 600 ~/.config/scanit/r2.env
```

Completa los cuatro campos de R2 juntos y configura los orígenes exactos del visor. Usa el [ejemplo de Bash](scanit.bashrc.example) si quieres cargar la configuración automáticamente. Para iniciar los dos procesos:

```bash
source ~/.config/scanit/r2.env
SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

`scripts/run-backend.sh` arranca la API en el puerto 8000 y el worker. Para usarlo solo desde el PC, deja el host predeterminado `127.0.0.1`. Para el iPhone, escucha en la red privada de desarrollo y aplica las [instrucciones de red](../GUIA-EJECUCION.md). Prueba `/health` y consulta la API en `/docs`.

## Configuración

| Variable | Uso |
| --- | --- |
| `SCANIT_HOST`, `SCANIT_PORT` | Dirección y puerto de escucha del script de arranque. |
| `SCANIT_DATA_DIR` | Ruta de SQLite, frames, trabajos y resultados. Usa una ruta absoluta al personalizarla para Docker. |
| `SCANIT_COLMAP_BINARY` | Ejecutable de COLMAP. Usa `colmap` por defecto. |
| `SCANIT_COLMAP_MVS_BINARY` | Ejecutable para las etapas densas. Puede apuntar a `scripts/colmap-docker.sh`. |
| `SCANIT_MVS_ENABLED`, `SCANIT_MODEL_MODE` | Disponibilidad de MVS y modo predeterminado del servidor. El valor por defecto del modo es `structure`. |
| `SCANIT_R2_*`, `SCANIT_VIEWER_ORIGINS` | Acceso al bucket privado y orígenes permitidos. Usa [r2.env.example](r2.env.example). |
| `SCANIT_PRESIGNED_URL_TTL_SECONDS` | Duración de los enlaces de lectura. El valor predeterminado es 900 s. |

Para el modo **Estructura** se usa el COLMAP local. **Detalle** y **Ambos** usan MVS con CUDA en su flujo habitual. Con Docker integrado en WSL y acceso a la GPU:

```bash
docker pull colmap/colmap:latest
scripts/colmap-docker.sh -h
SCANIT_COLMAP_MVS_BINARY="$PWD/scripts/colmap-docker.sh" \
  SCANIT_HOST=0.0.0.0 scripts/run-backend.sh
```

El script monta el directorio de datos y ejecuta la corrección de imágenes, PatchMatch y la fusión. El COLMAP local se encarga de SfM. Los parámetros y umbrales del procesamiento están en [config.py](scanit/config.py).

## Publicación, mediciones y permisos

- Los trabajos completados producen `model.glb` y `result.json` bajo `scans/<scan_id>/jobs/<job_id>/output/`. SQLite mantiene por separado los estados de procesamiento y publicación.
- Para aplicar CORS del bucket, desde la raíz y con las variables cargadas ejecuta `(cd backend && .venv/bin/python -m scanit.publication cors)`. Sin R2 configurado, los artefactos quedan locales.
- `GET /scans/{scan_id}/measurements` devuelve las cotas y su error. El guardado desde web usa `POST /scans/{scan_id}/measurements/reference` y una sesión de edición aprobada por el iPhone. La API vuelve a generar y publicar el JSON en segundo plano.
- Los acabados y muebles se guardan como diseños editables en SQLite. El visor consume esos diseños junto con los enlaces de los artefactos. Consulta la [autorización de edición](../docs/tasks/015b-owner-editing.md) y el [contrato de almacenamiento](../docs/contracts/storage-and-result.md).

## Desarrollo y validación

- [Contrato de API](../docs/contracts/api.md), [coordenadas y escalas](../docs/contracts/spatial-result.md) y [guía de ejecución](../GUIA-EJECUCION.md).
- Para ejecutar las pruebas del backend, usa `cd backend` seguido de `.venv/bin/python -m pytest`. La [guía de ejecución](../GUIA-EJECUCION.md#7-pruebas-opcional) documenta el caso del archivo local de configuración web. Comprueba por separado el flujo físico con iPhone, CUDA y R2.
