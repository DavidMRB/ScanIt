"""Publicación en Firebase Storage (Task 012).

Solo se publican los artefactos finales del MVP:

    scans/{scan_id}/model.glb
    scans/{scan_id}/result.json

El `JobStore` y el disco local siguen siendo la fuente de verdad; Firebase no
los sustituye. Sin Firestore, sin frames y sin artefactos intermedios.

Seguridad
---------
* La cuenta de servicio vive solo en el backend y **fuera del repositorio**: se
  indica con una ruta en una variable de entorno (`SCANIT_FIREBASE_CREDENTIALS`
  o `GOOGLE_APPLICATION_CREDENTIALS`); se rechaza una ruta dentro del repositorio.
* La escritura la hace solo el backend. Las reglas de Storage
  (`firebase/storage.rules`) deniegan toda lectura y escritura de clientes.
* La lectura se hace con URLs de descarga de Firebase: la URL lleva un token
  aleatorio por archivo (`firebaseStorageDownloadTokens`) que salta las reglas,
  así que quien tenga el enlace puede leer y nadie más. Los enlaces dan acceso
  a interiores de viviendas: no se registran en logs ni se comparten. Los
  tokens se conservan entre republicaciones para no invalidar enlaces.
* CORS del bucket para los orígenes del visor (`SCANIT_VIEWER_ORIGINS`).

Estados: `publication_status` es independiente de `processing_status`. Sin
bucket configurado la publicación queda desactivada y el escaneo sigue en
`NOT_PUBLISHED`; tras una subida verificada pasa a `PUBLISHED`; si falla, a
`FAILED` con el error en `publications` (`GET /models › publication_error`).

Orden: primero `model.glb` y después `result.json`, de modo que un
`result.json` publicado nunca apunta a un GLB que no existe.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

from .config import Settings
from .export import GLB_CONTENT_TYPE, assemble_result, conversion_artifacts, model_info
from .statuses import PublicationStatus
from .store import JobStore

logger = logging.getLogger("scanit.publication")

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MODEL_NAME, RESULT_NAME = "model.glb", "result.json"
JSON_CONTENT_TYPE = "application/json"
TOKEN_METADATA_KEY = "firebaseStorageDownloadTokens"
CORS_RESPONSE_HEADERS = ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Range"]


class PublicationError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


class StorageBackend(Protocol):
    def upload(self, storage_path: str, local_path: Path, content_type: str, download_token: str) -> None: ...

    def download_url(self, storage_path: str, download_token: str) -> str: ...


def storage_path(scan_id: str, name: str) -> str:
    return f"scans/{scan_id}/{name}"


class GcsStorage:
    """Firebase Storage es un bucket de Google Cloud Storage: se escribe con la
    cuenta de servicio del backend (`google-cloud-storage`)."""

    def __init__(self, bucket_name: str, credentials_path: str, timeout: float = 120.0):
        from google.cloud import storage   # importación tardía: el backend arranca sin Firebase

        self.bucket_name = bucket_name
        self.timeout = timeout
        self._client = storage.Client.from_service_account_json(credentials_path)
        self._bucket = self._client.bucket(bucket_name)

    def upload(self, storage_path: str, local_path: Path, content_type: str, download_token: str) -> None:
        blob = self._bucket.blob(storage_path)
        blob.metadata = {TOKEN_METADATA_KEY: download_token}
        blob.cache_control = "private, max-age=0, no-transform"
        blob.upload_from_filename(str(local_path), content_type=content_type, timeout=self.timeout)

    def download_url(self, storage_path: str, download_token: str) -> str:
        return (f"https://firebasestorage.googleapis.com/v0/b/{self.bucket_name}/o/"
                f"{quote(storage_path, safe='')}?alt=media&token={download_token}")

    def apply_cors(self, origins: tuple[str, ...], max_age_seconds: int) -> None:
        self._bucket.cors = cors_configuration(origins, max_age_seconds)
        self._bucket.patch()


def cors_configuration(origins: tuple[str, ...], max_age_seconds: int) -> list[dict[str, Any]]:
    """Solo lectura (`GET`/`HEAD`) desde los orígenes del visor."""
    if not origins:
        raise PublicationError("VIEWER_ORIGINS_MISSING",
                               "Define SCANIT_VIEWER_ORIGINS (orígenes del visor web, separados por comas).")
    if "*" in origins:
        raise PublicationError("VIEWER_ORIGINS_TOO_BROAD",
                               "No se admite '*' como origen: los modelos contienen interiores de viviendas.")
    return [{"origin": list(origins), "method": ["GET", "HEAD"], "responseHeader": CORS_RESPONSE_HEADERS,
             "maxAgeSeconds": max_age_seconds}]


def validate_credentials_path(path: str, repository_root: Path = REPOSITORY_ROOT) -> Path:
    """La cuenta de servicio debe existir y estar fuera del repositorio."""
    if not path:
        raise PublicationError("FIREBASE_CREDENTIALS_MISSING",
                               "Falta SCANIT_FIREBASE_CREDENTIALS (ruta a la cuenta de servicio, fuera del repositorio).")
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise PublicationError("FIREBASE_CREDENTIALS_NOT_FOUND", f"No existe el archivo de credenciales: {resolved}")
    if resolved == repository_root or repository_root in resolved.parents:
        raise PublicationError("FIREBASE_CREDENTIALS_IN_REPOSITORY",
                               "El archivo de credenciales está dentro del repositorio; muévelo fuera.")
    return resolved


def storage_from_settings(settings: Settings) -> GcsStorage | None:
    """`None` si no hay bucket (publicación desactivada). Con bucket, exige
    credenciales válidas y falla de forma explícita si faltan."""
    if not settings.firebase_bucket:
        return None
    credentials = validate_credentials_path(settings.firebase_credentials_path)
    try:
        return GcsStorage(settings.firebase_bucket, str(credentials), settings.upload_timeout_seconds)
    except Exception as exc:  # noqa: BLE001
        raise PublicationError("FIREBASE_CLIENT_FAILED",
                               f"No se pudo crear el cliente de Storage: {type(exc).__name__}") from exc


@dataclass
class PublicationOutcome:
    status: str                       # "published" | "not_configured" | "failed"
    urls: dict[str, str]
    error: tuple[str, str] | None = None


def _paths(settings: Settings, scan_id: str, job_id: str) -> tuple[Path, Path, Path]:
    output = settings.scan_dir(scan_id) / "jobs" / job_id / "output"
    return output, output / MODEL_NAME, output / RESULT_NAME


def _write_result(path: Path, result: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def publish_job(store: JobStore, settings: Settings, scan_id: str, job_id: str,
                storage: StorageBackend | None) -> PublicationOutcome:
    """Sube `model.glb` y después `result.json` (ya con `publication_status =
    PUBLISHED` y la URL del GLB). Nunca lanza: devuelve el resultado y deja
    registrado el estado en el `JobStore`. Reintentar reutiliza los tokens."""
    if storage is None:
        return PublicationOutcome("not_configured", {})
    output, glb, result_file = _paths(settings, scan_id, job_id)
    previous = store.get_publication(scan_id)
    model_token = previous["model_token"] if previous else str(uuid.uuid4())
    result_token = previous["result_token"] if previous else str(uuid.uuid4())
    model_path, result_path = storage_path(scan_id, MODEL_NAME), storage_path(scan_id, RESULT_NAME)
    pending = result_file.with_suffix(".json.pending")
    try:
        if not glb.is_file() or not result_file.is_file():
            raise PublicationError("ARTIFACTS_MISSING", f"Faltan model.glb o result.json en {output}.")
        storage.upload(model_path, glb, GLB_CONTENT_TYPE, model_token)
        model_url = storage.download_url(model_path, model_token)
        result_url = storage.download_url(result_path, result_token)
        model = model_info(scan_id, glb) | {"url": model_url}
        result = assemble_result(store, settings, scan_id, job_id, model, PublicationStatus.PUBLISHED.value)
        pending.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        storage.upload(result_path, pending, JSON_CONTENT_TYPE, result_token)
        os.replace(pending, result_file)
    except Exception as exc:  # noqa: BLE001 - se registra con un código explícito
        pending.unlink(missing_ok=True)
        code = exc.error_code if isinstance(exc, PublicationError) else "FIREBASE_UPLOAD_FAILED"
        message = exc.message if isinstance(exc, PublicationError) else f"{type(exc).__name__}: {exc}"
        store.save_publication(scan_id, job_id, PublicationStatus.FAILED, model_token, result_token,
                               previous["model_url"] if previous else None,
                               previous["result_url"] if previous else None, (code, message))
        logger.error("Escaneo %s: publicación fallida (%s)", scan_id, code)
        return PublicationOutcome("failed", {}, (code, message))
    store.save_publication(scan_id, job_id, PublicationStatus.PUBLISHED, model_token, result_token,
                           model_url, result_url)
    logger.info("Escaneo %s: publicado en Firebase Storage", scan_id)
    return PublicationOutcome("published", {MODEL_NAME: model_url, RESULT_NAME: result_url})


def refresh_result(store: JobStore, settings: Settings, scan_id: str, storage: StorageBackend | None) -> None:
    """Regenera `result.json` (p. ej. tras registrar `m_real`). Si el escaneo
    está publicado, vuelve a subir solo `result.json` con el mismo token. Un fallo
    de subida deja `publication_status = FAILED` y el error registrado; la
    reconstrucción no se repite. No lanza."""
    job = store.completed_job(scan_id)
    if job is None:
        return
    job_id = job["job_id"]
    _, glb, result_file = _paths(settings, scan_id, job_id)
    if not glb.is_file():
        return
    try:
        publication = store.get_publication(scan_id)
        published = (publication is not None and publication["status"] == PublicationStatus.PUBLISHED.value
                     and storage is not None)
        model = model_info(scan_id, glb)
        if published:
            assert publication is not None and storage is not None
            model["url"] = publication["model_url"]
            result = assemble_result(store, settings, scan_id, job_id, model, PublicationStatus.PUBLISHED.value)
            pending = result_file.with_suffix(".json.pending")
            pending.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            try:
                storage.upload(storage_path(scan_id, RESULT_NAME), pending, JSON_CONTENT_TYPE,
                               publication["result_token"])
            except Exception as exc:  # noqa: BLE001
                pending.unlink(missing_ok=True)
                store.save_publication(
                    scan_id, job_id, PublicationStatus.FAILED, publication["model_token"],
                    publication["result_token"], publication["model_url"], publication["result_url"],
                    ("FIREBASE_UPLOAD_FAILED", f"{type(exc).__name__}: {exc}"))
                logger.error("Escaneo %s: no se pudo republicar result.json", scan_id)
            else:
                os.replace(pending, result_file)
                return
        _write_result(result_file, assemble_result(store, settings, scan_id, job_id, model))
    except Exception:  # noqa: BLE001
        logger.exception("Escaneo %s: no se pudo regenerar result.json", scan_id)


def current_artifacts(store: JobStore, settings: Settings, scan_id: str, job: dict[str, Any]) -> list[dict[str, Any]]:
    """Artefactos con tamaño y hash actuales y la URL si se publicó."""
    output, glb, result_file = _paths(settings, scan_id, job["job_id"])
    if not (glb.is_file() and result_file.is_file()):
        return job["artifacts"]
    publication = store.get_publication(scan_id)
    urls: dict[str, str] = {}
    if publication and publication["status"] == PublicationStatus.PUBLISHED.value:
        urls = {MODEL_NAME: publication["model_url"], RESULT_NAME: publication["result_url"]}
    return conversion_artifacts(scan_id, job["job_id"], output, settings.scan_dir(scan_id), urls)


# --- Línea de comandos ---------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """`python -m scanit.publication publish <scan_id>` reintenta la publicación;
    `python -m scanit.publication cors` aplica el CORS del bucket."""
    parser = argparse.ArgumentParser(prog="scanit.publication")
    sub = parser.add_subparsers(dest="command", required=True)
    publish = sub.add_parser("publish", help="Publica (o reintenta) el último job completado de un escaneo")
    publish.add_argument("scan_id")
    sub.add_parser("cors", help="Aplica el CORS del bucket para SCANIT_VIEWER_ORIGINS")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    try:
        storage = storage_from_settings(settings)
        if storage is None:
            raise PublicationError("FIREBASE_NOT_CONFIGURED", "Define SCANIT_FIREBASE_BUCKET y las credenciales.")
        if args.command == "cors":
            storage.apply_cors(settings.viewer_origins, settings.cors_max_age_seconds)
            print(f"CORS aplicado a {settings.firebase_bucket} para {', '.join(settings.viewer_origins)}")
            return 0
        store = JobStore(settings.db_path, settings.max_job_log_chars)
        job = store.completed_job(args.scan_id)
        if job is None:
            raise PublicationError("JOB_NOT_COMPLETED", f"El escaneo '{args.scan_id}' no tiene un job completado.")
        outcome = publish_job(store, settings, args.scan_id, job["job_id"], storage)
    except PublicationError as exc:
        print(f"{exc.error_code}: {exc.message}", file=sys.stderr)
        return 1
    if outcome.status != "published":
        print(f"{outcome.error[0]}: {outcome.error[1]}" if outcome.error else outcome.status, file=sys.stderr)
        return 1
    print("Publicado: model.glb y result.json")      # las URLs son secretos de acceso: no se imprimen
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
