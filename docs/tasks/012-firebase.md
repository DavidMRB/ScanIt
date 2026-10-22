# Task 012 — Integrar Firebase

> **MVP-SCOPE §8:** solo Storage (GLB + `result.json`); sin Firestore ni frames. Incluye la subida al terminar el job.

## Specs
- 08-firebase.md
- 00-system-architecture.md

## Tipo
**MVP / persistencia**

## Objetivo
Subir los artefactos finales del MVP a Firebase Storage.

## Implementar
- Storage;
- rutas `scans/{scan_id}/model.glb` y `scans/{scan_id}/result.json`;
- subida desde el worker al completar el job;
- reglas de lectura y escritura;
- CORS del bucket;
- credenciales mediante variables de entorno.

## Criterios
- Un job completado publica `model.glb` y `result.json`.
- La app y el visor pueden recuperar ambos archivos.
- `result.json` conserva método, fuente de escala y estado métrico.

## Implementación

`backend/scanit/publication.py`, `publication_stage` en `worker.py` (estado
`CONVERTING`, etapa `publish`), tabla `publications` en el `JobStore`, y
`firebase/` (`storage.rules`, `firebase.json`, `cors.example.json`). Alcance
estricto: solo Storage, solo `model.glb` y `result.json`; sin Firestore, sin
frames, sin visor (Tasks 013-015).

- Configuración, solo por variables de entorno (nada sensible en el repositorio):
  `SCANIT_FIREBASE_BUCKET`, `SCANIT_FIREBASE_CREDENTIALS` (o
  `GOOGLE_APPLICATION_CREDENTIALS`; **ruta** a la cuenta de servicio) y
  `SCANIT_VIEWER_ORIGINS`. Sin bucket, la publicación está desactivada y el
  escaneo sigue en `NOT_PUBLISHED`, con un aviso en el log del worker. Con bucket
  y credenciales ausentes, inexistentes o **dentro del repositorio**, la API y el
  worker fallan al arrancar con un `error_code` explícito. El `.gitignore` excluye
  patrones de cuentas de servicio y `.env*`, y una prueba busca claves privadas
  en el repositorio.
- Rutas: `scans/{scan_id}/model.glb` y `scans/{scan_id}/result.json`.
- Orden: primero el GLB y después `result.json` (ya con `publication_status =
  PUBLISHED` y `model.url`), para que un resultado publicado nunca apunte a un
  GLB ausente. `result.json` se sube desde un archivo temporal y la copia local se
  reemplaza solo si la subida tuvo éxito.
- Acceso de lectura: URL de descarga de Firebase con un token aleatorio por
  archivo (`firebaseStorageDownloadTokens`). Las reglas (`storage.rules`)
  deniegan toda lectura y escritura de clientes; el token de la URL no depende de
  ellas, y la escritura es solo del backend. Quien tenga el enlace puede leer, y
  nadie puede listar el bucket. Los tokens se conservan entre reintentos. Las URLs
  no se escriben en el log del job ni en la salida de la CLI.
- CORS: `python -m scanit.publication cors` aplica al bucket solo `GET`/`HEAD`
  desde `SCANIT_VIEWER_ORIGINS`; rechaza `*` y una lista vacía.
- Estados: `publication_status` es independiente de `processing_status`. Un
  fallo de publicación **no** hace fallar el job: queda `COMPLETED` con
  `publication_status = FAILED`, el error en `GET /models › publication_error`
  y reintento con `python -m scanit.publication publish <scan_id>`. La subida
  ocurre antes de cerrar el job, de modo que cuando la app ve `COMPLETED` el
  estado de publicación ya es definitivo.
- `GET /models` devuelve los artefactos con tamaño y hash leídos del disco y,
  si está publicado, `url`: `{name, kind, content_type, local_path,
  storage_path, size_bytes, sha256, url}`. Esta es la forma definitiva de
  `artifacts`; el visor (013-014) y la app leerán `url` de aquí.
- `m_real`: al registrarlo, el backend regenera `result.json` en segundo plano y,
  si está publicado, vuelve a subir solo ese archivo con el mismo token (el
  registro requiere acceso al backend, red local). Si la subida falla, el estado
  pasa a `FAILED` y se reintenta con la CLI. Fuera de la red local el visor es de
  solo lectura.

Configuración en Firebase (una vez, fuera del código):

```bash
export SCANIT_FIREBASE_BUCKET=<proyecto>.firebasestorage.app
export SCANIT_FIREBASE_CREDENTIALS=$HOME/.secrets/scanit-service-account.json   # fuera del repositorio
export SCANIT_VIEWER_ORIGINS=https://<origen-del-visor>
cd backend && source .venv/bin/activate
python -m scanit.publication cors            # CORS del bucket
firebase deploy --only storage --config ../firebase/firebase.json   # reglas (Firebase CLI)
```

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 117 tests (~75 s)
```

Verificado con un almacenamiento simulado (`FakeStorage`) y un cliente de Google
simulado: orden de subida, tipos de contenido, tokens y URLs, `result.json`
publicado y copia local idénticos, estados `PUBLISHED`/`FAILED`/`NOT_PUBLISHED`,
reintento con los mismos tokens, fallo del GLB sin subir `result.json`,
republicación con `m_real` (también vía API), el job `COMPLETED` aunque falle la
publicación, que las URLs no entren en el log, validación de credenciales
(ausentes, inexistentes, dentro del repositorio), lectura de la configuración del
entorno, CORS (solo lectura, sin `*`), `GcsStorage` (metadatos del token, tipo de
contenido, URL, `bucket.patch`) y que no haya claves privadas en el repositorio.

**No verificado (pendiente con Firebase real):** subida real a un bucket con la
cuenta de servicio, que el token de descarga se respete como esperamos (URL
accesible sin autenticación y bucket no listable), que las reglas desplegadas
denieguen el acceso por SDK, que el CORS se aplique y se refleje en las
respuestas de `firebasestorage.googleapis.com`, el comportamiento del plan Blaze
y las cuotas (MVP-SCOPE §10), y la lectura desde el visor y desde `WKWebView`.
`publication_status` solo llegará a `PUBLISHED` en un entorno con bucket y
credenciales configurados.
