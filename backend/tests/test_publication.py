"""Publicación en Cloudflare R2 (Tasks 012 y 012b).

* La lógica de publicación (orden, verificación, estados, reintentos,
  republicación con `m_real`, URLs bajo demanda, logs) se prueba con un
  `FakeStorage` que cumple `StorageBackend`.
* `R2Storage` se prueba contra la API S3 real de `boto3` emulada por `moto`
  (`mock_aws`): subida, `head_object`, URL prefirmada descargable y CORS.
* No hay credenciales ni bucket de R2 reales en este entorno; lo que exige
  Cloudflare real queda documentado como pendiente."""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import boto3
import numpy as np
import pytest
import requests
from fastapi.testclient import TestClient
from moto import mock_aws

from scanit.app import create_app
from scanit.config import Settings
from scanit.export import GLB_CONTENT_TYPE, assemble_result, model_info, write_glb
from scanit.publication import (MODEL_NAME, RESULT_NAME, R2Storage, PublicationError, cors_rules,
                                current_artifacts, describe_error, publish_job, refresh_result,
                                storage_from_settings, with_presigned_urls)
from scanit.worker import JobContext, publication_stage

from .test_export import stored  # noqa: F401  (fixture)
from .test_geometry import rect_result, settings  # noqa: F401  (fixtures de las que depende `stored`)

ENDPOINT = "https://0123456789abcdef.r2.cloudflarestorage.com"
ACCESS_KEY = "AKIA_TEST_ACCESS_KEY_ID"
SECRET_KEY = "test-secret-access-key-do-not-log"
BUCKET = "scanit-private"
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class FakeStorage:
    """Cumple `StorageBackend`. Registra las operaciones; puede fallar en una de ellas."""

    def __init__(self, fail_upload=(), fail_verify=()):
        self.objects: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail_upload, self.fail_verify = set(fail_upload), set(fail_verify)
        self.signed = 0

    def upload(self, key, local_path, content_type, *, created_at=None):
        self.calls.append(("upload", key))
        if key.rsplit("/", 1)[-1] in self.fail_upload:
            raise ConnectionError(f"red caída hacia {ENDPOINT}/{BUCKET}/{key}")
        self.objects[key] = {"data": Path(local_path).read_bytes(), "content_type": content_type, "created_at": created_at}

    def verify(self, key, size_bytes):
        self.calls.append(("verify", key))
        if key.rsplit("/", 1)[-1] in self.fail_verify:
            raise PublicationError("OBJECT_SIZE_MISMATCH", f"El objeto '{key}' no coincide.")
        assert len(self.objects[key]["data"]) == size_bytes

    def presigned_get_url(self, key, expires_in):
        self.signed += 1
        return f"https://signed.example/{BUCKET}/{key}?X-Amz-Expires={expires_in}&X-Amz-Signature=sig{self.signed}"


@pytest.fixture
def completed(stored):  # noqa: F811
    """Escaneo con un job reclamado y su directorio `output/` ya generado."""
    settings, client, store, scan_id = stored
    store.create_job(scan_id, {})
    job_id = store.claim_next_job()["job_id"]
    jobs = settings.scan_dir(scan_id) / "jobs"
    (jobs / "job-1").rename(jobs / job_id)
    output = jobs / job_id / "output"
    output.mkdir()
    glb = output / MODEL_NAME
    write_glb(glb, np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32), None, None,
              np.array([[0, 1, 2]], dtype=np.uint32), {"unit": "m"})
    result = assemble_result(store, settings, scan_id, job_id, model_info(scan_id, glb))
    (output / RESULT_NAME).write_text(json.dumps(result))
    return settings, client, store, scan_id, job_id, output


def uploaded_result(fake, scan_id):
    return json.loads(fake.objects[f"scans/{scan_id}/{RESULT_NAME}"]["data"])


def client_with(settings, storage):
    return TestClient(create_app(settings, storage), raise_server_exceptions=False)


# --- Orden, verificación y estados ----------------------------------------------------

def test_publish_uploads_and_verifies_the_glb_before_result_json(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    assert publish_job(store, settings, scan_id, job_id, fake).status == "published"
    model_key, result_key = f"scans/{scan_id}/model.glb", f"scans/{scan_id}/result.json"
    # El GLB se sube y verifica ANTES de subir result.json, y ambos se verifican antes de publicar.
    assert fake.calls == [("upload", model_key), ("verify", model_key), ("upload", result_key), ("verify", result_key)]
    assert fake.objects[model_key]["content_type"] == GLB_CONTENT_TYPE
    assert fake.objects[result_key]["content_type"] == "application/json"
    assert fake.objects[model_key]["data"] == (output / MODEL_NAME).read_bytes()

    published = uploaded_result(fake, scan_id)
    assert published["created_at"] == store.get_scan(scan_id)["created_at"]
    assert all(obj["created_at"] == published["created_at"] for obj in fake.objects.values())
    assert published["publication_status"] == "PUBLISHED"
    assert published["model"]["storage_key"] == model_key and "path" not in published["model"]
    assert json.loads((output / RESULT_NAME).read_text()) == published          # la copia local coincide
    # Ninguna URL (caducan) en result.json.
    assert "http" not in json.dumps(published) and '"url"' not in json.dumps(published)
    assert not list(output.glob("*.pending"))
    assert store.get_scan(scan_id)["publication_status"] == "PUBLISHED"
    publication = store.get_publication(scan_id)
    assert publication["status"] == "PUBLISHED" and publication["error_code"] is None
    assert set(publication) == {"scan_id", "job_id", "status", "error_code", "error_message", "updated_at"}  # sin URLs


def test_without_r2_the_scan_stays_not_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    outcome = publish_job(store, settings, scan_id, job_id, None)
    assert outcome.status == "not_configured"
    assert store.get_scan(scan_id)["publication_status"] == "NOT_PUBLISHED"
    assert store.get_publication(scan_id) is None
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "NOT_PUBLISHED"


def test_glb_failure_never_uploads_result_json(completed):
    settings, client, store, scan_id, job_id, output = completed
    for fake in (FakeStorage(fail_upload=[MODEL_NAME]), FakeStorage(fail_verify=[MODEL_NAME])):
        outcome = publish_job(store, settings, scan_id, job_id, fake)
        assert outcome.status == "failed"
        assert f"scans/{scan_id}/result.json" not in fake.objects
        assert store.get_scan(scan_id)["publication_status"] == "FAILED"
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "NOT_PUBLISHED"


@pytest.mark.parametrize("failure", [{"fail_upload": [RESULT_NAME]}, {"fail_verify": [RESULT_NAME]}])
def test_result_failure_is_never_published_and_retry_succeeds(completed, failure):
    settings, client, store, scan_id, job_id, output = completed
    broken = FakeStorage(**failure)
    outcome = publish_job(store, settings, scan_id, job_id, broken)
    assert outcome.status == "failed" and outcome.error[0] in {"R2_UPLOAD_FAILED", "OBJECT_SIZE_MISMATCH"}
    assert store.get_scan(scan_id)["publication_status"] == "FAILED"       # nunca PUBLISHED
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "NOT_PUBLISHED"   # local intacto
    assert not list(output.glob("*.pending"))

    store.complete_job(job_id, [])
    models = client_with(settings, FakeStorage()).get(f"/scans/{scan_id}/models").json()
    assert models["publication_status"] == "FAILED" and models["publication_error"]["error_code"] == outcome.error[0]
    assert all("url" not in a for a in models["artifacts"])

    working = FakeStorage()
    assert publish_job(store, settings, scan_id, job_id, working).status == "published"      # reintento
    assert store.get_scan(scan_id)["publication_status"] == "PUBLISHED"
    assert store.get_publication(scan_id)["error_code"] is None


def test_missing_artifacts_fail_explicitly(completed):
    settings, client, store, scan_id, job_id, output = completed
    (output / MODEL_NAME).unlink()
    outcome = publish_job(store, settings, scan_id, job_id, FakeStorage())
    assert outcome.status == "failed" and outcome.error[0] == "ARTIFACTS_MISSING"


def test_error_messages_never_contain_urls_or_account_ids(completed):
    settings, client, store, scan_id, job_id, output = completed
    publish_job(store, settings, scan_id, job_id, FakeStorage(fail_upload=[MODEL_NAME]))
    message = store.get_publication(scan_id)["error_message"]
    assert "http" not in message and "0123456789abcdef" not in message
    assert describe_error(ConnectionError(f"no conecta con {ENDPOINT}/x?X-Amz-Signature=abc")) == \
        "ConnectionError: no conecta con <url>"


# --- URLs prefirmadas bajo demanda ------------------------------------------------------

def test_models_returns_storage_keys_and_fresh_presigned_urls_only_when_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    store.complete_job(job_id, [])
    app = client_with(settings, fake)

    before = app.get(f"/scans/{scan_id}/models").json()                    # aún sin publicar
    assert before["publication_status"] == "NOT_PUBLISHED"
    assert [a["storage_key"] for a in before["artifacts"]] == [f"scans/{scan_id}/model.glb",
                                                               f"scans/{scan_id}/result.json"]
    assert all("url" not in a for a in before["artifacts"]) and fake.signed == 0

    publish_job(store, settings, scan_id, job_id, fake)
    first = app.get(f"/scans/{scan_id}/models").json()
    second = app.get(f"/scans/{scan_id}/models").json()
    assert first["publication_status"] == "PUBLISHED"
    for artifact in first["artifacts"]:
        assert set(artifact) >= {"name", "kind", "content_type", "storage_key", "size_bytes", "sha256", "url",
                                 "url_expires_at"}
        assert artifact["url"].startswith("https://signed.example/") and artifact["storage_key"] in artifact["url"]
        assert f"X-Amz-Expires={settings.presigned_url_ttl_seconds}" in artifact["url"]
        assert datetime.fromisoformat(artifact["url_expires_at"]) > datetime.now(timezone.utc)
    # Se generan en cada petición (no hay una URL permanente) y no se almacenan.
    assert first["artifacts"][0]["url"] != second["artifacts"][0]["url"]
    assert all("url" not in a for a in store.completed_job(scan_id)["artifacts"])
    assert not any("signed.example" in str(v) for v in store.get_publication(scan_id).values())
    assert "signed.example" not in (output / RESULT_NAME).read_text()


def test_published_scan_without_storage_cannot_sign_urls(completed):
    settings, client, store, scan_id, job_id, output = completed
    publish_job(store, settings, scan_id, job_id, FakeStorage())
    store.complete_job(job_id, [])
    r = client_with(settings, None).get(f"/scans/{scan_id}/models")
    assert r.status_code == 503 and r.json()["error_code"] == "STORAGE_NOT_CONFIGURED"


def test_presigned_ttl_is_validated():
    with pytest.raises(PublicationError) as exc:
        with_presigned_urls([{"storage_key": "k"}], FakeStorage(), 0)
    assert exc.value.error_code == "PRESIGNED_TTL_INVALID"
    with pytest.raises(PublicationError):
        with_presigned_urls([{"storage_key": "k"}], FakeStorage(), 8 * 24 * 3600)
    assert with_presigned_urls([{"storage_key": "k"}], FakeStorage(), 60)[0]["url"].endswith("sig1")


# --- Worker --------------------------------------------------------------------------------

def test_publication_stage_completes_the_job_even_when_publication_fails(completed):
    settings, client, store, scan_id, job_id, output = completed
    ctx = JobContext(store, settings, store.get_job(job_id), FakeStorage(fail_upload=[RESULT_NAME]))
    artifacts = publication_stage(ctx, output.parent / "colmap")
    job = store.get_job(job_id)
    assert job["processing_status"] == "COMPLETED"           # procesamiento y publicación son independientes
    assert store.get_scan(scan_id)["publication_status"] == "FAILED"
    assert [a["name"] for a in artifacts] == [MODEL_NAME, RESULT_NAME] and all("url" not in a for a in artifacts)
    assert "R2_UPLOAD_FAILED" in job["log"]


def test_publication_stage_with_r2_publishes_and_stores_no_urls(completed):
    settings, client, store, scan_id, job_id, output = completed
    ctx = JobContext(store, settings, store.get_job(job_id), FakeStorage())
    artifacts = publication_stage(ctx, output.parent / "colmap")
    assert store.get_scan(scan_id)["publication_status"] == "PUBLISHED"
    assert [a["storage_key"] for a in artifacts] == [f"scans/{scan_id}/model.glb", f"scans/{scan_id}/result.json"]
    assert all("url" not in a for a in artifacts) and all("url" not in a for a in store.get_job(job_id)["artifacts"])


def test_publication_stage_without_r2_logs_it_and_keeps_not_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    publication_stage(JobContext(store, settings, store.get_job(job_id)), output.parent / "colmap")
    assert store.get_job(job_id)["processing_status"] == "COMPLETED"
    assert store.get_scan(scan_id)["publication_status"] == "NOT_PUBLISHED"
    assert "R2 no configurado" in store.get_job(job_id)["log"]


def test_no_secrets_or_urls_in_logs(completed, caplog):
    settings, client, store, scan_id, job_id, output = completed
    caplog.set_level(logging.DEBUG, logger="scanit")
    fake = FakeStorage()
    ctx = JobContext(store, settings, store.get_job(job_id), fake)
    publication_stage(ctx, output.parent / "colmap")
    app = client_with(settings, fake)
    app.get(f"/scans/{scan_id}/models")
    broken = FakeStorage(fail_upload=[MODEL_NAME])
    publish_job(store, settings, scan_id, job_id, broken)
    text = "\n".join(r.getMessage() for r in caplog.records) + store.get_job(job_id)["log"]
    for forbidden in ("signed.example", "X-Amz", "https://", ENDPOINT, SECRET_KEY, ACCESS_KEY):
        assert forbidden not in text


# --- m_real ----------------------------------------------------------------------------------

def test_registering_m_real_republishes_result_json_only(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    publish_job(store, settings, scan_id, job_id, fake)
    store.complete_job(job_id, [])
    fake.calls.clear()
    r = client_with(settings, fake).post(f"/scans/{scan_id}/measurement-references",
                                         json={"measurement_id": "room-height", "m_real": 2.4})
    assert r.status_code == 201
    assert fake.calls == [("upload", f"scans/{scan_id}/result.json"), ("verify", f"scans/{scan_id}/result.json")]
    result = uploaded_result(fake, scan_id)
    height = next(m for m in result["measurements"] if m["measurement_id"] == "room-height")
    assert height["m_real"] == 2.4 and height["error_status"] == "computed" and result["publication_status"] == "PUBLISHED"
    assert json.loads((output / RESULT_NAME).read_text()) == result


def test_failed_republish_marks_the_publication_failed(completed):
    settings, client, store, scan_id, job_id, output = completed
    publish_job(store, settings, scan_id, job_id, FakeStorage())
    store.complete_job(job_id, [])
    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    refresh_result(store, settings, scan_id, FakeStorage(fail_upload=[RESULT_NAME]))
    publication = store.get_publication(scan_id)
    assert publication["status"] == "FAILED" and publication["error_code"] == "R2_UPLOAD_FAILED"
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "FAILED"


def test_m_real_without_publication_only_regenerates_the_local_file(completed):
    settings, client, store, scan_id, job_id, output = completed
    store.complete_job(job_id, [])
    fake = FakeStorage()
    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    refresh_result(store, settings, scan_id, fake)
    local = json.loads((output / RESULT_NAME).read_text())
    assert next(m for m in local["measurements"] if m["measurement_id"] == "room-height")["m_real"] == 2.4
    assert fake.calls == [] and local["publication_status"] == "NOT_PUBLISHED"
    assert current_artifacts(store, settings, scan_id, store.completed_job(scan_id))[1]["size_bytes"] == \
        (output / RESULT_NAME).stat().st_size


# --- Configuración -------------------------------------------------------------------------------

def configured(**overrides):
    values = dict(r2_bucket=BUCKET, r2_endpoint=ENDPOINT, r2_access_key_id=ACCESS_KEY,
                  r2_secret_access_key=SECRET_KEY)
    return Settings(**{**values, **overrides})


def test_no_r2_variables_disables_publication():
    assert storage_from_settings(Settings()) is None


@pytest.mark.parametrize("missing, variable", [
    ("r2_bucket", "SCANIT_R2_BUCKET"), ("r2_endpoint", "SCANIT_R2_ENDPOINT"),
    ("r2_access_key_id", "SCANIT_R2_ACCESS_KEY_ID"), ("r2_secret_access_key", "SCANIT_R2_SECRET_ACCESS_KEY")])
def test_incomplete_configuration_fails_naming_the_variable_not_the_values(missing, variable):
    with pytest.raises(PublicationError) as exc:
        storage_from_settings(configured(**{missing: ""}))
    assert exc.value.error_code == "R2_CONFIG_INCOMPLETE" and variable in exc.value.message
    for value in (BUCKET, ENDPOINT, ACCESS_KEY, SECRET_KEY):
        assert value not in exc.value.message


def test_endpoint_must_be_https_and_ttl_in_range():
    with pytest.raises(PublicationError) as exc:
        storage_from_settings(configured(r2_endpoint="http://insecure.example"))
    assert exc.value.error_code == "R2_ENDPOINT_INVALID"
    with pytest.raises(PublicationError) as exc:
        storage_from_settings(configured(presigned_url_ttl_seconds=0))
    assert exc.value.error_code == "PRESIGNED_TTL_INVALID"


def test_complete_configuration_builds_an_s3_client_for_r2():
    storage = storage_from_settings(configured())
    assert isinstance(storage, R2Storage)
    config = storage._client.meta.config
    assert storage._client.meta.endpoint_url == ENDPOINT and storage._client.meta.region_name == "auto"
    assert config.signature_version == "s3v4" and config.s3["addressing_style"] == "path"
    assert config.request_checksum_calculation == "when_required"        # R2 no admite los checksums por defecto


def test_settings_do_not_print_secrets():
    text = repr(configured())
    assert SECRET_KEY not in text and ACCESS_KEY not in text and "r2_secret_access_key" not in text


def test_settings_from_environment(monkeypatch, tmp_path):
    for name in ("SCANIT_R2_BUCKET", "SCANIT_R2_ENDPOINT", "SCANIT_R2_ACCESS_KEY_ID", "SCANIT_R2_SECRET_ACCESS_KEY",
                 "SCANIT_VIEWER_ORIGINS", "SCANIT_DATA_DIR", "SCANIT_PRESIGNED_URL_TTL_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings.from_env()
    assert defaults.r2_bucket == "" and defaults.viewer_origins == () and defaults.presigned_url_ttl_seconds == 900
    monkeypatch.setenv("SCANIT_R2_BUCKET", BUCKET)
    monkeypatch.setenv("SCANIT_R2_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("SCANIT_R2_ACCESS_KEY_ID", ACCESS_KEY)
    monkeypatch.setenv("SCANIT_R2_SECRET_ACCESS_KEY", SECRET_KEY)
    monkeypatch.setenv("SCANIT_VIEWER_ORIGINS", "https://viewer.example/, http://localhost:5173")
    monkeypatch.setenv("SCANIT_PRESIGNED_URL_TTL_SECONDS", "600")
    monkeypatch.setenv("SCANIT_DATA_DIR", str(tmp_path))
    loaded = Settings.from_env()
    assert (loaded.r2_bucket, loaded.r2_endpoint, loaded.r2_access_key_id, loaded.r2_secret_access_key) == \
        (BUCKET, ENDPOINT, ACCESS_KEY, SECRET_KEY)
    assert loaded.viewer_origins == ("https://viewer.example", "http://localhost:5173")
    assert loaded.presigned_url_ttl_seconds == 600 and loaded.data_dir == tmp_path


def test_mvs_enabled_from_environment(monkeypatch):
    monkeypatch.delenv("SCANIT_MVS_ENABLED", raising=False)
    assert Settings.from_env().mvs_enabled is True
    monkeypatch.setenv("SCANIT_MVS_ENABLED", "false")
    assert Settings.from_env().mvs_enabled is False
    monkeypatch.setenv("SCANIT_MVS_ENABLED", "TRUE")
    assert Settings.from_env().mvs_enabled is True
    monkeypatch.setenv("SCANIT_MVS_ENABLED", "quiza")
    with pytest.raises(ValueError, match="SCANIT_MVS_ENABLED"):
        Settings.from_env()


def test_default_model_mode_from_environment(monkeypatch):
    monkeypatch.delenv("SCANIT_MODEL_MODE", raising=False)
    assert Settings.from_env().default_model_mode == "structure"
    monkeypatch.setenv("SCANIT_MODEL_MODE", "both")
    assert Settings.from_env().default_model_mode == "both"
    monkeypatch.setenv("SCANIT_MODEL_MODE", "todo")
    with pytest.raises(ValueError, match="SCANIT_MODEL_MODE"):
        Settings.from_env()


def test_colmap_binary_from_environment(monkeypatch):
    monkeypatch.delenv("SCANIT_COLMAP_BINARY", raising=False)
    assert Settings.from_env().colmap_binary == "colmap"
    monkeypatch.setenv("SCANIT_COLMAP_BINARY", "/opt/colmap-docker.sh")
    assert Settings.from_env().colmap_binary == "/opt/colmap-docker.sh"
    monkeypatch.delenv("SCANIT_COLMAP_MVS_BINARY", raising=False)
    assert Settings.from_env().colmap_mvs_binary == ""
    monkeypatch.setenv("SCANIT_COLMAP_MVS_BINARY", "/opt/colmap-mvs.sh")
    assert Settings.from_env().colmap_mvs_binary == "/opt/colmap-mvs.sh"


def test_cors_rules_are_read_only_and_never_wildcard():
    assert cors_rules(("https://viewer.example",), 600) == [{
        "AllowedOrigins": ["https://viewer.example"], "AllowedMethods": ["GET", "HEAD"], "AllowedHeaders": ["Range"],
        "ExposeHeaders": ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag"],
        "MaxAgeSeconds": 600}]
    # El visor de la app iOS (Task 014) es un origen más; no necesita ningún tratamiento especial.
    assert cors_rules(("https://viewer.example", "scanit-viewer://app"), 60)[0]["AllowedOrigins"] == [
        "https://viewer.example", "scanit-viewer://app"]
    for bad, code in (((), "VIEWER_ORIGINS_MISSING"), (("*",), "VIEWER_ORIGINS_TOO_BROAD"),
                      (("https://*.example",), "VIEWER_ORIGINS_TOO_BROAD")):
        with pytest.raises(PublicationError) as exc:
            cors_rules(bad, 600)
        assert exc.value.error_code == code


# --- R2Storage contra la API S3 (boto3 + moto) -----------------------------------------------------

@pytest.fixture
def s3(monkeypatch):
    monkeypatch.setenv("MOTO_S3_CUSTOM_ENDPOINTS", ENDPOINT)       # moto trata el endpoint de R2 como S3
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with mock_aws():
        # El bucket se crea con otro cliente (moto no conoce la región `auto` de R2).
        boto3.client("s3", region_name="us-east-1", endpoint_url=ENDPOINT, aws_access_key_id=ACCESS_KEY,
                     aws_secret_access_key=SECRET_KEY).create_bucket(Bucket=BUCKET)
        yield R2Storage(BUCKET, ENDPOINT, ACCESS_KEY, SECRET_KEY)


def objects(storage):
    return {o["Key"]: o["Size"] for o in storage._client.list_objects_v2(Bucket=BUCKET).get("Contents", [])}


def test_r2_upload_and_verify(s3, tmp_path):
    local = tmp_path / "m.glb"
    local.write_bytes(b"x" * 1000)
    s3.upload("scans/s1/model.glb", local, GLB_CONTENT_TYPE)
    head = s3._client.head_object(Bucket=BUCKET, Key="scans/s1/model.glb")
    assert objects(s3) == {"scans/s1/model.glb": 1000}
    assert head["ContentType"] == GLB_CONTENT_TYPE and head["CacheControl"] == "private, max-age=0, no-transform"
    s3.verify("scans/s1/model.glb", 1000)
    with pytest.raises(PublicationError) as exc:
        s3.verify("scans/s1/model.glb", 999)
    assert exc.value.error_code == "OBJECT_SIZE_MISMATCH"
    with pytest.raises(PublicationError) as exc:
        s3.verify("scans/s1/missing.glb", 1)
    assert exc.value.error_code == "OBJECT_NOT_AVAILABLE"


def test_r2_presigned_url_is_get_only_limited_and_downloadable(s3, tmp_path):
    local = tmp_path / "r.json"
    local.write_bytes(b'{"ok": true}')
    s3.upload("scans/s1/result.json", local, "application/json")
    url = s3.presigned_get_url("scans/s1/result.json", 600)
    parsed, query = urlparse(url), parse_qs(urlparse(url).query)
    assert parsed.scheme == "https" and parsed.netloc == "0123456789abcdef.r2.cloudflarestorage.com"
    assert parsed.path == f"/{BUCKET}/scans/s1/result.json"
    assert query["X-Amz-Expires"] == ["600"] and query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert "X-Amz-Signature" in query and ACCESS_KEY in query["X-Amz-Credential"][0]
    assert SECRET_KEY not in url                                    # la clave secreta nunca viaja en la URL
    assert "/auto/s3/aws4_request" in query["X-Amz-Credential"][0]  # región `auto`, servicio s3
    assert requests.get(url, timeout=10).content == b'{"ok": true}'
    # Una URL de GET no sirve para otra operación: el método firmado es GET.
    assert "X-Amz-SignedHeaders" in query and query["X-Amz-SignedHeaders"] == ["host"]


def test_r2_cors_applies_only_get_and_head_for_the_configured_origins(s3):
    s3.apply_cors(("https://viewer.example",), 600)
    rules = s3._client.get_bucket_cors(Bucket=BUCKET)["CORSRules"]
    assert len(rules) == 1 and rules[0]["AllowedOrigins"] == ["https://viewer.example"]
    assert rules[0]["AllowedMethods"] == ["GET", "HEAD"] and rules[0]["MaxAgeSeconds"] == 600
    with pytest.raises(PublicationError):
        s3.apply_cors(("*",), 600)


def test_r2_storage_never_makes_the_bucket_public(tmp_path):
    client = mock.MagicMock()
    storage = R2Storage(BUCKET, ENDPOINT, ACCESS_KEY, SECRET_KEY, client=client)
    local = tmp_path / "m.glb"
    local.write_bytes(b"x")
    storage.upload("k", local, GLB_CONTENT_TYPE, created_at="2026-11-30T08:02:33+00:00")
    storage.apply_cors(("https://viewer.example",), 60)
    storage.presigned_get_url("k", 60)
    called = {c[0] for c in client.mock_calls}
    assert called == {"upload_file", "put_bucket_cors", "generate_presigned_url"}   # sin ACL, política ni acceso público
    assert "ACL" not in client.upload_file.call_args.kwargs["ExtraArgs"]
    assert client.upload_file.call_args.kwargs["ExtraArgs"]["Metadata"] == {"created-at": "2026-11-30T08:02:33+00:00"}
    assert client.generate_presigned_url.call_args.kwargs["HttpMethod"] == "GET"


def test_full_publication_over_the_s3_api(completed, s3):
    settings, client, store, scan_id, job_id, output = completed
    assert publish_job(store, settings, scan_id, job_id, s3).status == "published"
    assert set(objects(s3)) == {f"scans/{scan_id}/model.glb", f"scans/{scan_id}/result.json"}
    store.complete_job(job_id, [])
    models = client_with(settings, s3).get(f"/scans/{scan_id}/models").json()
    by_name = {a["name"]: a for a in models["artifacts"]}
    assert requests.get(by_name[MODEL_NAME]["url"], timeout=10).content == (output / MODEL_NAME).read_bytes()
    remote = requests.get(by_name[RESULT_NAME]["url"], timeout=10).json()
    assert models["created_at"] == remote["created_at"] == store.get_scan(scan_id)["created_at"]
    assert remote["publication_status"] == "PUBLISHED" and remote["model"]["storage_key"] == by_name[MODEL_NAME]["storage_key"]
    assert "X-Amz" not in json.dumps(remote)
    # Falla simulada del servicio: el estado queda FAILED y no se publica nada nuevo.
    with mock.patch.object(s3._client, "upload_file", side_effect=ConnectionError(f"sin red: {ENDPOINT}")):
        assert publish_job(store, settings, scan_id, job_id, s3).status == "failed"
    assert store.get_scan(scan_id)["publication_status"] == "FAILED"


# --- Secretos fuera del repositorio ------------------------------------------------------------------

def test_no_secrets_in_the_repository():
    marker = "BEGIN " + "PRIVATE KEY"
    skip = {".venv", ".git", "data", ".build", "xtool", "__pycache__", "node_modules"}
    offenders, env_files = [], []
    for path in REPOSITORY_ROOT.rglob("*"):
        if not path.is_file() or skip & set(path.parts):
            continue
        if path.name.startswith(".env"):
            env_files.append(str(path.relative_to(REPOSITORY_ROOT)))
        elif path.suffix in {".json", ".py", ".md", ".swift", ".plist", ".yml", ".txt", ".toml"} and path != Path(__file__):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if marker in text or "SCANIT_R2_SECRET_ACCESS_KEY=" in text:
                offenders.append(str(path.relative_to(REPOSITORY_ROOT)))
    assert offenders == [] and env_files == []
    gitignore = (REPOSITORY_ROOT / ".gitignore").read_text()
    assert ".env" in gitignore


def test_no_firebase_implementation_remains():
    forbidden = ("firebase_admin", "google.cloud", "google-cloud-storage", "firebaseStorageDownloadTokens",
                 "FIREBASE_", "firebase_bucket")
    source = [p for p in (REPOSITORY_ROOT / "backend" / "scanit").rglob("*.py")] + [REPOSITORY_ROOT / "backend" / "requirements.txt"]
    assert [str(p) for p in source if any(f in p.read_text(encoding="utf-8") for f in forbidden)] == []
    assert not (REPOSITORY_ROOT / "firebase").exists()
