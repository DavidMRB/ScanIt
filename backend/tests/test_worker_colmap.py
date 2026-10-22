"""API → worker → COLMAP de extremo a extremo (sin MVS: la build local no tiene CUDA)."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.store import JobStore
from scanit.worker import colmap_pipeline, run_once

from . import synthetic_room as room
from .test_colmap import dataset  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(shutil.which("colmap") is None, reason="COLMAP no instalado")


def upload_all(client, scan_id, images, frames):
    for f in frames:
        fid = f["frame_id"]
        meta = {
            "frame_id": fid, "file": f"frames/{fid}.jpg", "timestamp": float(fid[-6:]),
            "camera_transform": {"rows": 4, "columns": 4, "convention": "arkit-camera-to-world",
                                 "values": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
            "intrinsics": {"rows": 3, "columns": 3, "convention": "pixel", "values": room.K.tolist()},
            "image_width": room.W, "image_height": room.H,
            "tracking_state": "normal", "orientation": "landscape_right",
        }
        r = client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [meta]})},
                        files=[("files", (f"{fid}.jpg", (images / f"{fid}.jpg").read_bytes(), "image/jpeg"))])
        assert r.status_code == 200, r.text


def test_job_reconstructs_then_fails_explicitly_until_next_stages_exist(dataset, tmp_path):  # noqa: F811
    _, images, frames, _ = dataset
    settings = replace(Settings(), data_dir=tmp_path)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)

    bad = client.post(f"/scans/{scan_id}/process", json={"parameters": {"nope": 1}})
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_JOB_PARAMETERS"

    job = client.post(f"/scans/{scan_id}/process", json={"parameters": {"run_mvs": False}}).json()
    store = JobStore(settings.db_path)
    assert run_once(store, settings, colmap_pipeline) is True

    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["processing_status"] == "FAILED"
    assert done["error"]["error_code"] == "PIPELINE_NOT_IMPLEMENTED"
    assert "imágenes registradas" in done["log"]

    result = json.loads((Path(settings.scan_dir(scan_id)) / "jobs" / job["job_id"] / "colmap"
                         / "colmap_result.json").read_text())
    assert result["sfm"]["registered_count"] >= 22 and result["mvs"]["status"] == "skipped"


def test_mvs_without_cuda_fails_the_job_with_explicit_code(dataset, tmp_path):  # noqa: F811
    from scanit.colmap import colmap_has_cuda
    if colmap_has_cuda("colmap"):
        pytest.skip("solo para builds sin CUDA")
    _, images, frames, _ = dataset
    settings = replace(Settings(), data_dir=tmp_path)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)
    job = client.post(f"/scans/{scan_id}/process").json()  # run_mvs por defecto
    run_once(JobStore(settings.db_path), settings, colmap_pipeline)
    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["error"]["error_code"] == "MVS_CUDA_UNAVAILABLE"
    assert done["processing_status"] == "FAILED"
