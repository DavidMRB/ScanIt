"""Publicación de artefactos en Cloudflare R2 (Tasks 012 y 012b).

ScanIt utiliza Cloudflare R2 como object storage. El bucket es privado y los
artefactos se sirven al visor mediante URLs prefirmadas generadas bajo demanda.

Solo se publican los artefactos finales del MVP:

    scans/{scan_id}/model.glb
    scans/{scan_id}/result.json

El `JobStore` y el disco local siguen siendo la fuente de verdad; el almacenamiento
de objetos no los sustituye. Sin frames ni artefactos intermedios.

Acceso y seguridad
------------------
* R2 se usa por su API compatible con S3 (`boto3`). Endpoint, bucket y claves
  vienen **solo de variables de entorno** (`SCANIT_R2_*`); nada sensible se guarda
  en el repositorio, en la app iOS ni en el visor. `Settings` no imprime los
  secretos (`repr=False`) y los mensajes de error se sanean.
* El bucket es **privado**: no se configura acceso público (ni `r2.dev` ni dominio
  personalizado) ni ACL, y el código nunca cambia esa configuración.
* La lectura se hace con URLs prefirmadas (SigV4, solo `GET` de un objeto, con
  caducidad). Se generan bajo demanda (`GET /models`), **no se almacenan** ni se
  escriben en `result.json`, en la base de datos o en los logs. Los modelos
  contienen interiores de viviendas: las URLs no se comparten.
* CORS del bucket: solo `GET`/`HEAD` desde `SCANIT_VIEWER_ORIGINS`, nunca `*`.

Identificación de objetos: `storage_key` (`scans/{scan_id}/model.glb`). El visor lo
obtiene de `GET /models` junto con una URL fresca.

Estados: `publication_status` es independiente de `processing_status`. Sin
configuración de R2 la publicación queda desactivada y el escaneo sigue en
`NOT_PUBLISHED`; tras subir y verificar ambos objetos pasa a `PUBLISHED`; si falla,
a `FAILED` con el error en `publications` (`GET /models › publication_error`) y se
puede reintentar.

Orden: `model.glb` se sube y se verifica antes de subir `result.json`, y el escaneo
solo se marca `PUBLISHED` cuando ambos objetos existen con el tamaño esperado.
"""

from __future__ import annotations

import argparse
import fcntl
from contextlib import contextmanager
import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from .config import Settings
from .export import GLB_CONTENT_TYPE, assemble_result, conversion_artifacts, model_info
from .statuses import PublicationStatus
from .store import JobStore

logger = logging.getLogger("scanit.publication")

MODEL_NAME, RESULT_NAME = "model.glb", "result.json"
JSON_CONTENT_TYPE = "application/json"
MAX_PRESIGNED_TTL_SECONDS = 7 * 24 * 3600          # límite de S3/R2 para URLs prefirmadas
CORS_EXPOSE_HEADERS = ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag"]
R2_VARIABLES = {
    "r2_bucket": "SCANIT_R2_BUCKET",
    "r2_endpoint": "SCANIT_R2_ENDPOINT",
    "r2_access_key_id": "SCANIT_R2_ACCESS_KEY_ID",
    "r2_secret_access_key": "SCANIT_R2_SECRET_ACCESS_KEY",
}
_URL = re.compile(r"https?://\S+")


class PublicationError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


class StorageBackend(Protocol):
    """Proveedor de object storage. R2 es la implementación actual; la interfaz
    mantiene el proveedor reemplazable."""

    def upload(self, key: str, local_path: Path, content_type: str, *, created_at: str | None = None) -> None: ...

    def delete(self, key: str) -> None: ...

    def verify(self, key: str, size_bytes: int) -> None:
        """Lanza `PublicationError` si el objeto no existe o su tamaño no coincide."""

    def presigned_get_url(self, key: str, expires_in: int) -> str:
        """URL de solo lectura de ese objeto, válida `expires_in` segundos."""


def storage_key(scan_id: str, name: str) -> str:
    return f"scans/{scan_id}/{name}"


def describe_error(exc: BaseException) -> str:
    """Mensaje seguro para registrar o devolver: sin URLs (llevan el identificador
    de cuenta de R2) y sin el texto crudo del cliente, que podría incluir datos de
    la petición."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict) and isinstance(response.get("Error"), dict):
        code = str(response["Error"].get("Code", "desconocido"))
        return f"{type(exc).__name__} ({code})"
    return _URL.sub("<url>", f"{type(exc).__name__}: {exc}")[:300]


class R2Storage:
    """Cloudflare R2 mediante su API compatible con S3."""

    def __init__(self, bucket: str, endpoint: str, access_key_id: str, secret_access_key: str,
                 timeout: float = 120.0, client: Any = None):
        self.bucket = bucket
        if client is None:
            import boto3                                  # importación tardía: el backend arranca sin R2
            from botocore.config import Config

            client = boto3.client(
                "s3", endpoint_url=endpoint, aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key, region_name="auto",
                config=Config(
                    signature_version="s3v4", s3={"addressing_style": "path"},
                    retries={"max_attempts": 3, "mode": "standard"},
                    connect_timeout=10, read_timeout=timeout,
                    # R2 no admite las sumas de verificación que boto3 añade por defecto.
                    request_checksum_calculation="when_required",
                    response_checksum_validation="when_required"))
        self._client = client

    def upload(self, key: str, local_path: Path, content_type: str, *, created_at: str | None = None) -> None:
        args: dict[str, Any] = {"ContentType": content_type, "CacheControl": "private, max-age=0, no-transform"}
        if created_at is not None:
            args["Metadata"] = {"created-at": created_at}
        self._client.upload_file(str(local_path), self.bucket, key, ExtraArgs=args)

    def verify(self, key: str, size_bytes: int) -> None:
        try:
            head = self._client.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            raise PublicationError("OBJECT_NOT_AVAILABLE",
                                   f"El objeto '{key}' no está disponible tras la subida ({describe_error(exc)}).") from exc
        if int(head["ContentLength"]) != size_bytes:
            raise PublicationError("OBJECT_SIZE_MISMATCH",
                                   f"El objeto '{key}' mide {head['ContentLength']} bytes; se esperaban {size_bytes}.")

    def presigned_get_url(self, key: str, expires_in: int) -> str:
        return self._client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_in, HttpMethod="GET")

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def apply_cors(self, origins: tuple[str, ...], max_age_seconds: int) -> None:
        self._client.put_bucket_cors(Bucket=self.bucket,
                                     CORSConfiguration={"CORSRules": cors_rules(origins, max_age_seconds)})


def cors_rules(origins: tuple[str, ...], max_age_seconds: int) -> list[dict[str, Any]]:
    """Solo lectura (`GET`/`HEAD`) desde los orígenes del visor. Formato de la API S3."""
    if not origins:
        raise PublicationError("VIEWER_ORIGINS_MISSING",
                               "Define SCANIT_VIEWER_ORIGINS (orígenes del visor web, separados por comas).")
    if any("*" in origin for origin in origins):
        raise PublicationError("VIEWER_ORIGINS_TOO_BROAD",
                               "No se admite '*' como origen: los modelos contienen interiores de viviendas.")
    return [{"AllowedOrigins": list(origins), "AllowedMethods": ["GET", "HEAD"], "AllowedHeaders": ["Range"],
             "ExposeHeaders": CORS_EXPOSE_HEADERS, "MaxAgeSeconds": max_age_seconds}]


def validate_ttl(seconds: int) -> int:
    if not 1 <= seconds <= MAX_PRESIGNED_TTL_SECONDS:
        raise PublicationError("PRESIGNED_TTL_INVALID",
                               f"La vigencia de las URLs prefirmadas debe estar entre 1 y {MAX_PRESIGNED_TTL_SECONDS} segundos.")
    return seconds


def storage_from_settings(settings: Settings) -> R2Storage | None:
    """`None` si no hay ninguna variable `SCANIT_R2_*` (publicación desactivada).
    Con configuración parcial falla de forma explícita, nombrando las variables
    que faltan (nunca sus valores)."""
    values = {name: getattr(settings, name) for name in R2_VARIABLES}
    if not any(values.values()):
        return None
    missing = [variable for name, variable in R2_VARIABLES.items() if not values[name]]
    if missing:
        raise PublicationError("R2_CONFIG_INCOMPLETE", f"Falta configurar: {', '.join(missing)}.")
    if not settings.r2_endpoint.startswith("https://"):
        raise PublicationError("R2_ENDPOINT_INVALID", "SCANIT_R2_ENDPOINT debe ser una URL https://.")
    validate_ttl(settings.presigned_url_ttl_seconds)
    try:
        return R2Storage(settings.r2_bucket, settings.r2_endpoint, settings.r2_access_key_id,
                         settings.r2_secret_access_key, settings.upload_timeout_seconds)
    except Exception as exc:  # noqa: BLE001
        raise PublicationError("R2_CLIENT_FAILED", f"No se pudo crear el cliente de R2: {describe_error(exc)}") from exc


@dataclass
class PublicationOutcome:
    status: str                       # "published" | "not_configured" | "failed"
    error: tuple[str, str] | None = None


def _paths(settings: Settings, scan_id: str, job_id: str) -> tuple[Path, Path, Path]:
    output = settings.scan_dir(scan_id) / "jobs" / job_id / "output"
    return output, output / MODEL_NAME, output / RESULT_NAME


def _error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, PublicationError):
        return exc.error_code, exc.message
    return "R2_UPLOAD_FAILED", describe_error(exc)


@contextmanager
def _publication_lock(settings: Settings, scan_id: str):
    """Serializa las mutaciones de R2 por escaneo entre API, worker y CLI."""
    directory = settings.scan_dir(scan_id)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".publication.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish_job(store: JobStore, settings: Settings, scan_id: str, job_id: str,
                storage: StorageBackend | None) -> PublicationOutcome:
    with _publication_lock(settings, scan_id):
        return _publish_job(store, settings, scan_id, job_id, storage)


def _publish_job(store: JobStore, settings: Settings, scan_id: str, job_id: str,
                 storage: StorageBackend | None) -> PublicationOutcome:
    """Sube `model.glb`, lo verifica, sube `result.json` (con `publication_status =
    PUBLISHED`), lo verifica y solo entonces marca el escaneo `PUBLISHED`. Nunca
    lanza: devuelve el resultado y deja registrado el estado. Reintentar es
    seguro (los objetos se sobrescriben)."""
    if storage is None:
        return PublicationOutcome("not_configured")
    output, glb, result_file = _paths(settings, scan_id, job_id)
    model_key, result_key = storage_key(scan_id, MODEL_NAME), storage_key(scan_id, RESULT_NAME)
    pending = result_file.with_suffix(".json.pending")
    try:
        if not glb.is_file() or not result_file.is_file():
            raise PublicationError("ARTIFACTS_MISSING", f"Faltan model.glb o result.json en {output}.")
        model = model_info(scan_id, glb)
        result = assemble_result(store, settings, scan_id, job_id, model, PublicationStatus.PUBLISHED.value)
        storage.upload(model_key, glb, GLB_CONTENT_TYPE, created_at=result["created_at"])
        storage.verify(model_key, model["size_bytes"])          # el resultado nunca apunta a un GLB ausente
        pending.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        storage.upload(result_key, pending, JSON_CONTENT_TYPE, created_at=result["created_at"])
        storage.verify(result_key, pending.stat().st_size)
        os.replace(pending, result_file)
    except Exception as exc:  # noqa: BLE001 - se registra con un código explícito
        pending.unlink(missing_ok=True)
        code, message = _error(exc)
        store.save_publication(scan_id, job_id, PublicationStatus.FAILED, (code, message))
        logger.error("Escaneo %s: publicación fallida (%s)", scan_id, code)
        return PublicationOutcome("failed", (code, message))
    store.save_publication(scan_id, job_id, PublicationStatus.PUBLISHED)
    logger.info("Escaneo %s: publicado", scan_id)
    return PublicationOutcome("published")


def _write_result(path: Path, result: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def delete_publication(store: JobStore, settings: Settings, scan_id: str, job_id: str,
                       storage: StorageBackend) -> None:
    with _publication_lock(settings, scan_id):
        # Se dejan de emitir URLs antes de iniciar el borrado, también si se interrumpe.
        store.save_publication(scan_id, job_id, PublicationStatus.FAILED,
                               ("R2_DELETE_PENDING", "El borrado en Cloudflare está pendiente."))
        try:
            storage.delete(storage_key(scan_id, MODEL_NAME))
            storage.delete(storage_key(scan_id, RESULT_NAME))
        except Exception as exc:  # noqa: BLE001
            message = f"No se pudo completar el borrado en Cloudflare ({describe_error(exc)}). Vuelve a intentarlo."
            store.save_publication(scan_id, job_id, PublicationStatus.FAILED, ("R2_DELETE_FAILED", message))
            raise PublicationError("R2_DELETE_FAILED", message) from exc
        store.save_publication(scan_id, job_id, PublicationStatus.NOT_PUBLISHED)
        _refresh_result(store, settings, scan_id, None)


def refresh_result(store: JobStore, settings: Settings, scan_id: str, storage: StorageBackend | None) -> None:
    with _publication_lock(settings, scan_id):
        _refresh_result(store, settings, scan_id, storage)


def _refresh_result(store: JobStore, settings: Settings, scan_id: str, storage: StorageBackend | None) -> None:
    """Regenera `result.json` (p. ej. tras registrar `m_real`). Si el escaneo
    está publicado, vuelve a subir solo `result.json`. Un fallo de subida deja
    `publication_status = FAILED` con el error registrado; la reconstrucción no se
    repite. No lanza."""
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
            assert storage is not None
            result = assemble_result(store, settings, scan_id, job_id, model, PublicationStatus.PUBLISHED.value)
            pending = result_file.with_suffix(".json.pending")
            pending.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            try:
                storage.upload(storage_key(scan_id, RESULT_NAME), pending, JSON_CONTENT_TYPE,
                               created_at=result["created_at"])
                storage.verify(storage_key(scan_id, RESULT_NAME), pending.stat().st_size)
            except Exception as exc:  # noqa: BLE001
                pending.unlink(missing_ok=True)
                store.save_publication(scan_id, job_id, PublicationStatus.FAILED, _error(exc))
                logger.error("Escaneo %s: no se pudo republicar result.json", scan_id)
            else:
                os.replace(pending, result_file)
                return
        _write_result(result_file, assemble_result(store, settings, scan_id, job_id, model))
    except Exception:  # noqa: BLE001
        logger.exception("Escaneo %s: no se pudo regenerar result.json", scan_id)


def current_artifacts(store: JobStore, settings: Settings, scan_id: str, job: dict[str, Any]) -> list[dict[str, Any]]:
    """Artefactos con tamaño y hash actuales, identificados por `storage_key`. No
    llevan URL: esa se genera bajo demanda con `with_presigned_urls`."""
    output, glb, result_file = _paths(settings, scan_id, job["job_id"])
    if not (glb.is_file() and result_file.is_file()):
        return job["artifacts"]
    return conversion_artifacts(scan_id, job["job_id"], output, settings.scan_dir(scan_id))


def with_presigned_urls(artifacts: list[dict[str, Any]], storage: StorageBackend, expires_in: int,
                        now: datetime | None = None) -> list[dict[str, Any]]:
    """Copia de los artefactos con `url` prefirmada y `url_expires_at`. Efímeras:
    solo para la respuesta; no se guardan ni se registran."""
    expires_in = validate_ttl(expires_in)
    expires_at = ((now or datetime.now(timezone.utc)) + timedelta(seconds=expires_in)).isoformat(timespec="seconds")
    return [{**artifact, "url": storage.presigned_get_url(artifact["storage_key"], expires_in),
             "url_expires_at": expires_at} for artifact in artifacts]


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
            raise PublicationError("R2_NOT_CONFIGURED", "Define las variables SCANIT_R2_* (ver docs/tasks/012b-r2-migration.md).")
        if args.command == "cors":
            try:
                storage.apply_cors(settings.viewer_origins, settings.cors_max_age_seconds)
            except PublicationError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise PublicationError("R2_CORS_FAILED", f"No se pudo aplicar el CORS: {describe_error(exc)}") from exc
            print(f"CORS aplicado al bucket para {', '.join(settings.viewer_origins)}")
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
    print("Publicado: model.glb y result.json")      # las URLs prefirmadas no se imprimen
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
