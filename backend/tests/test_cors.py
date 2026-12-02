"""CORS del backend para el visor web (Task 013).

El navegador del visor (otro origen) llama a `GET /scans/{id}/models` para obtener
las URLs prefirmadas; sin CORS el navegador bloquearía la respuesta. Solo se permite
lectura y solo desde `SCANIT_VIEWER_ORIGINS`; nunca `*`."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings

VIEWER = "http://127.0.0.1:5173"


def client(tmp_path, origins=(VIEWER,)):
    return TestClient(create_app(replace(Settings(), data_dir=tmp_path, viewer_origins=tuple(origins))))


def test_allowed_origin_can_read_models(tmp_path):
    c = client(tmp_path)
    scan_id = c.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    r = c.get(f"/scans/{scan_id}/models", headers={"Origin": VIEWER})
    assert r.status_code == 404                                    # aún sin job, pero con cabeceras CORS
    assert r.headers["access-control-allow-origin"] == VIEWER
    assert "access-control-allow-credentials" not in r.headers


def test_other_origins_get_no_cors_headers(tmp_path):
    c = client(tmp_path)
    r = c.get("/scans/nope/models", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_preflight_only_allows_get(tmp_path):
    c = client(tmp_path)
    ok = c.options("/scans/x/models", headers={"Origin": VIEWER, "Access-Control-Request-Method": "GET"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-methods"] == "GET"
    for method in ("POST", "PUT", "DELETE"):
        denied = c.options("/scans/x/models", headers={"Origin": VIEWER, "Access-Control-Request-Method": method})
        assert denied.status_code == 400


def test_finish_preflight_allows_put_only_for_configured_origin_and_path(tmp_path):
    c = client(tmp_path)
    headers = {"Origin": VIEWER, "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type"}
    result = c.options("/scans/x/finishes", headers=headers)
    assert result.status_code == 200 and result.headers["access-control-allow-origin"] == VIEWER
    assert c.options("/scans/x/metric-reference", headers=headers).status_code == 400
    assert c.options("/scans/x/finishes", headers={**headers, "Origin": "https://other.example"}).status_code == 400


def test_without_viewer_origins_cors_is_off(tmp_path):
    c = client(tmp_path, origins=())
    r = c.get("/scans/nope/models", headers={"Origin": VIEWER})
    assert "access-control-allow-origin" not in r.headers


def test_wildcard_origins_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        client(tmp_path, origins=("*",))


def test_the_ios_app_viewer_origin_is_accepted(tmp_path):
    """La app iOS sirve el visor en `scanit-viewer://app` (Task 014): ese origen se configura igual que los demás."""
    origin = "scanit-viewer://app"
    c = client(tmp_path, origins=(origin,))
    r = c.get("/scans/nope/models", headers={"Origin": origin})
    assert r.headers["access-control-allow-origin"] == origin
    assert "access-control-allow-origin" not in c.get("/scans/nope/models", headers={"Origin": VIEWER}).headers
