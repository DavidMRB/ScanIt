"""Publicación en Firebase Storage (Task 012) contra un almacenamiento simulado.

No hay credenciales ni bucket reales en este entorno: la lógica (orden, tokens,
estados, reintentos, republicación con `m_real`, CORS, validación de
credenciales) se prueba con `FakeStorage`, y `GcsStorage` con un cliente de
Google simulado. Lo que exige un bucket real queda sin probar (ver la task)."""

import json
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.export import GLB_CONTENT_TYPE, assemble_result, model_info, write_glb
from scanit.publication import (MODEL_NAME, REPOSITORY_ROOT, RESULT_NAME, GcsStorage, PublicationError,
                                cors_configuration, current_artifacts, publish_job, refresh_result,
                                storage_from_settings, validate_credentials_path)
from scanit.worker import JobContext, publication_stage

from .test_export import stored  # noqa: F401  (fixture)
from .test_geometry import rect_result, settings  # noqa: F401  (fixtures de las que depende `stored`)


class FakeStorage:
    """Registra las subidas en orden; puede fallar en rutas concretas."""

    def __init__(self, fail_on=()):
        self.objects: dict[str, dict] = {}
        self.order: list[str] = []
        self.fail_on = set(fail_on)

    def upload(self, storage_path, local_path, content_type, download_token):
        if any(storage_path.endswith(name) for name in self.fail_on):
            raise ConnectionError("red caída (simulada)")
        self.objects[storage_path] = {"data": Path(local_path).read_bytes(), "content_type": content_type,
                                      "token": download_token}
        self.order.append(storage_path)

    def download_url(self, storage_path, download_token):
        return f"https://storage.example/{storage_path}?token={download_token}"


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


# --- Publicación ------------------------------------------------------------------

def test_publish_uploads_glb_then_result_and_marks_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    outcome = publish_job(store, settings, scan_id, job_id, fake)
    assert outcome.status == "published" and set(outcome.urls) == {MODEL_NAME, RESULT_NAME}
    # El GLB va primero: un result.json publicado nunca apunta a un GLB ausente.
    assert fake.order == [f"scans/{scan_id}/model.glb", f"scans/{scan_id}/result.json"]
    glb, result = (fake.objects[p] for p in fake.order)
    assert glb["content_type"] == GLB_CONTENT_TYPE and result["content_type"] == "application/json"
    assert glb["data"] == (output / MODEL_NAME).read_bytes() and glb["token"] != result["token"]

    published = uploaded_result(fake, scan_id)
    assert published["publication_status"] == "PUBLISHED"
    assert published["model"]["url"] == outcome.urls[MODEL_NAME]
    assert published["model"]["path"] == f"scans/{scan_id}/model.glb"
    assert (published["scale_source"], published["metric_status"]) == ("aruco_scan", "approximate")
    assert json.loads((output / RESULT_NAME).read_text()) == published        # la copia local coincide
    assert not list(output.glob("*.pending"))

    assert store.get_scan(scan_id)["publication_status"] == "PUBLISHED"
    publication = store.get_publication(scan_id)
    assert publication["status"] == "PUBLISHED" and publication["error_code"] is None


def test_without_firebase_the_scan_stays_not_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    outcome = publish_job(store, settings, scan_id, job_id, None)
    assert outcome.status == "not_configured" and outcome.urls == {}
    assert store.get_scan(scan_id)["publication_status"] == "NOT_PUBLISHED"
    assert store.get_publication(scan_id) is None
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "NOT_PUBLISHED"


def test_failed_upload_is_recorded_and_retry_reuses_the_tokens(completed):
    settings, client, store, scan_id, job_id, output = completed
    broken = FakeStorage(fail_on=[RESULT_NAME])
    outcome = publish_job(store, settings, scan_id, job_id, broken)
    assert outcome.status == "failed" and outcome.error[0] == "FIREBASE_UPLOAD_FAILED"
    assert store.get_scan(scan_id)["publication_status"] == "FAILED"
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "NOT_PUBLISHED"   # local intacto
    first_tokens = {k: store.get_publication(scan_id)[k] for k in ("model_token", "result_token")}

    store.complete_job(job_id, [])
    models = client.get(f"/scans/{scan_id}/models").json()
    assert models["publication_status"] == "FAILED"
    assert models["publication_error"]["error_code"] == "FIREBASE_UPLOAD_FAILED"
    assert all("url" not in a for a in models["artifacts"])

    working = FakeStorage()
    assert publish_job(store, settings, scan_id, job_id, working).status == "published"
    publication = store.get_publication(scan_id)
    assert {k: publication[k] for k in first_tokens} == first_tokens           # los enlaces no cambian
    assert publication["error_code"] is None and store.get_scan(scan_id)["publication_status"] == "PUBLISHED"
    assert client.get(f"/scans/{scan_id}/models").json()["publication_error"] is None


def test_glb_failure_never_uploads_result_json(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage(fail_on=[MODEL_NAME])
    assert publish_job(store, settings, scan_id, job_id, fake).status == "failed"
    assert fake.objects == {}


def test_missing_artifacts_fail_explicitly(completed):
    settings, client, store, scan_id, job_id, output = completed
    (output / MODEL_NAME).unlink()
    outcome = publish_job(store, settings, scan_id, job_id, FakeStorage())
    assert outcome.status == "failed" and outcome.error[0] == "ARTIFACTS_MISSING"


# --- Worker y API --------------------------------------------------------------------

def test_publication_stage_completes_the_job_even_when_publication_fails(completed):
    settings, client, store, scan_id, job_id, output = completed
    ctx = JobContext(store, settings, store.get_job(job_id), FakeStorage(fail_on=[RESULT_NAME]))
    artifacts = publication_stage(ctx, output.parent / "colmap")
    job = store.get_job(job_id)
    assert job["processing_status"] == "COMPLETED"                  # procesamiento y publicación son independientes
    assert store.get_scan(scan_id)["publication_status"] == "FAILED"
    assert [a["name"] for a in artifacts] == [MODEL_NAME, RESULT_NAME] and all("url" not in a for a in artifacts)
    assert "FIREBASE_UPLOAD_FAILED" in job["log"]


def test_publication_stage_with_firebase_returns_urls_and_never_logs_them(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    ctx = JobContext(store, settings, store.get_job(job_id), fake)
    artifacts = publication_stage(ctx, output.parent / "colmap")
    assert all(a["url"].startswith("https://storage.example/scans/") for a in artifacts)
    assert "token=" not in store.get_job(job_id)["log"] and "https://" not in store.get_job(job_id)["log"]
    models = client.get(f"/scans/{scan_id}/models").json()
    assert models["publication_status"] == "PUBLISHED"
    assert {a["name"]: a["url"] for a in models["artifacts"]} == {a["name"]: a["url"] for a in artifacts}
    # Tamaño y hash salen del disco, no de lo guardado al completar.
    assert models["artifacts"][1]["sha256"] == artifacts[1]["sha256"]


def test_publication_stage_without_firebase_logs_it_and_keeps_not_published(completed):
    settings, client, store, scan_id, job_id, output = completed
    artifacts = publication_stage(JobContext(store, settings, store.get_job(job_id)), output.parent / "colmap")
    assert store.get_job(job_id)["processing_status"] == "COMPLETED"
    assert store.get_scan(scan_id)["publication_status"] == "NOT_PUBLISHED"
    assert all("url" not in a for a in artifacts) and "Firebase no configurado" in store.get_job(job_id)["log"]


def test_registering_m_real_republishes_result_json_with_the_same_token(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    publish_job(store, settings, scan_id, job_id, fake)
    store.complete_job(job_id, [])
    token = fake.objects[f"scans/{scan_id}/result.json"]["token"]
    app_client = TestClient(create_app(settings, fake))
    r = app_client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    assert r.status_code == 201
    result = uploaded_result(fake, scan_id)
    height = next(m for m in result["measurements"] if m["measurement_id"] == "room-height")
    assert height["m_real"] == 2.4 and height["error_status"] == "computed"
    assert result["publication_status"] == "PUBLISHED" and fake.objects[f"scans/{scan_id}/result.json"]["token"] == token
    assert fake.order.count(f"scans/{scan_id}/model.glb") == 1             # el GLB no se vuelve a subir
    assert json.loads((output / RESULT_NAME).read_text()) == result


def test_failed_republish_marks_the_publication_failed(completed):
    settings, client, store, scan_id, job_id, output = completed
    fake = FakeStorage()
    publish_job(store, settings, scan_id, job_id, fake)
    store.complete_job(job_id, [])
    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    refresh_result(store, settings, scan_id, FakeStorage(fail_on=[RESULT_NAME]))
    publication = store.get_publication(scan_id)
    assert publication["status"] == "FAILED" and publication["error_code"] == "FIREBASE_UPLOAD_FAILED"
    assert json.loads((output / RESULT_NAME).read_text())["publication_status"] == "FAILED"
    assert publication["model_url"]                                   # los enlaces se conservan para el reintento


def test_m_real_without_publication_only_regenerates_the_local_file(completed):
    settings, client, store, scan_id, job_id, output = completed
    store.complete_job(job_id, [])
    fake = FakeStorage()
    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    refresh_result(store, settings, scan_id, fake)
    local = json.loads((output / RESULT_NAME).read_text())
    assert next(m for m in local["measurements"] if m["measurement_id"] == "room-height")["m_real"] == 2.4
    assert fake.objects == {} and local["publication_status"] == "NOT_PUBLISHED"
    assert current_artifacts(store, settings, scan_id, store.completed_job(scan_id))[1]["size_bytes"] == \
        (output / RESULT_NAME).stat().st_size


# --- Configuración y credenciales ----------------------------------------------------

def test_credentials_must_exist_and_live_outside_the_repository(tmp_path):
    with pytest.raises(PublicationError) as exc:
        validate_credentials_path("")
    assert exc.value.error_code == "FIREBASE_CREDENTIALS_MISSING"
    with pytest.raises(PublicationError) as exc:
        validate_credentials_path(str(tmp_path / "nope.json"))
    assert exc.value.error_code == "FIREBASE_CREDENTIALS_NOT_FOUND"
    inside = REPOSITORY_ROOT / "backend" / "data" / "_credentials_probe.json"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("{}")
    try:
        with pytest.raises(PublicationError) as exc:
            validate_credentials_path(str(inside))
        assert exc.value.error_code == "FIREBASE_CREDENTIALS_IN_REPOSITORY"
    finally:
        inside.unlink()
    outside = tmp_path / "service-account.json"
    outside.write_text("{}")
    assert validate_credentials_path(str(outside)) == outside.resolve()


def test_storage_from_settings(tmp_path):
    assert storage_from_settings(Settings()) is None                               # sin bucket: desactivado
    with pytest.raises(PublicationError) as exc:
        storage_from_settings(Settings(firebase_bucket="demo.appspot.com"))        # bucket sin credenciales
    assert exc.value.error_code == "FIREBASE_CREDENTIALS_MISSING"
    credentials = tmp_path / "sa.json"
    credentials.write_text("{}")
    with mock.patch("google.cloud.storage.Client.from_service_account_json") as client:
        storage = storage_from_settings(Settings(firebase_bucket="demo.appspot.com",
                                                 firebase_credentials_path=str(credentials)))
    assert isinstance(storage, GcsStorage) and client.call_args.args == (str(credentials.resolve()),)


def test_settings_from_environment(monkeypatch, tmp_path):
    for name in ("SCANIT_FIREBASE_BUCKET", "SCANIT_FIREBASE_CREDENTIALS", "GOOGLE_APPLICATION_CREDENTIALS",
                 "SCANIT_VIEWER_ORIGINS", "SCANIT_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings.from_env()
    assert defaults.firebase_bucket == "" and defaults.viewer_origins == ()
    monkeypatch.setenv("SCANIT_FIREBASE_BUCKET", "demo.firebasestorage.app")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/secure/sa.json")
    monkeypatch.setenv("SCANIT_VIEWER_ORIGINS", "https://viewer.example/, http://localhost:5173")
    monkeypatch.setenv("SCANIT_DATA_DIR", str(tmp_path))
    configured = Settings.from_env()
    assert configured.firebase_bucket == "demo.firebasestorage.app"
    assert configured.firebase_credentials_path == "/secure/sa.json"
    assert configured.viewer_origins == ("https://viewer.example", "http://localhost:5173")
    assert configured.data_dir == tmp_path
    monkeypatch.setenv("SCANIT_FIREBASE_CREDENTIALS", "/other/sa.json")           # tiene prioridad
    assert Settings.from_env().firebase_credentials_path == "/other/sa.json"


def test_cors_is_read_only_and_never_wildcard():
    config = cors_configuration(("https://viewer.example",), 600)
    assert config == [{"origin": ["https://viewer.example"], "method": ["GET", "HEAD"],
                       "responseHeader": ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Range"],
                       "maxAgeSeconds": 600}]
    for bad, code in (((), "VIEWER_ORIGINS_MISSING"), (("*",), "VIEWER_ORIGINS_TOO_BROAD")):
        with pytest.raises(PublicationError) as exc:
            cors_configuration(bad, 600)
        assert exc.value.error_code == code


# --- GcsStorage con un cliente de Google simulado ------------------------------------

def test_gcs_storage_sets_the_download_token_and_content_type(tmp_path):
    local = tmp_path / "x.glb"
    local.write_bytes(b"glb")
    with mock.patch("google.cloud.storage.Client.from_service_account_json") as from_json:
        bucket = from_json.return_value.bucket.return_value
        storage = GcsStorage("demo.firebasestorage.app", "/secure/sa.json", timeout=30)
        storage.upload("scans/scan-1/model.glb", local, GLB_CONTENT_TYPE, "tok-1")
        storage.apply_cors(("https://viewer.example",), 600)
    from_json.return_value.bucket.assert_called_once_with("demo.firebasestorage.app")
    bucket.blob.assert_called_once_with("scans/scan-1/model.glb")
    blob = bucket.blob.return_value
    assert blob.metadata == {"firebaseStorageDownloadTokens": "tok-1"}
    blob.upload_from_filename.assert_called_once_with(str(local), content_type=GLB_CONTENT_TYPE, timeout=30)
    assert bucket.cors[0]["origin"] == ["https://viewer.example"] and bucket.cors[0]["method"] == ["GET", "HEAD"]
    bucket.patch.assert_called_once_with()
    assert storage.download_url("scans/scan-1/model.glb", "tok-1") == (
        "https://firebasestorage.googleapis.com/v0/b/demo.firebasestorage.app/o/"
        "scans%2Fscan-1%2Fmodel.glb?alt=media&token=tok-1")


# --- Secretos fuera del repositorio -----------------------------------------------------

def test_no_private_keys_in_the_repository():
    marker = "BEGIN " + "PRIVATE KEY"
    offenders = []
    for path in REPOSITORY_ROOT.rglob("*"):
        if (path.is_file() and path.suffix in {".json", ".py", ".md", ".swift", ".plist", ".rules", ".yml", ".txt"}
                and not {".venv", ".git", "data", ".build", "xtool", "__pycache__"} & set(path.parts)
                and path != Path(__file__)):
            if marker in path.read_text(encoding="utf-8", errors="ignore"):
                offenders.append(str(path.relative_to(REPOSITORY_ROOT)))
    assert offenders == []
