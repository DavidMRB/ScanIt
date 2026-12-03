"""API → worker → COLMAP de extremo a extremo (sin MVS: la build local no tiene CUDA)."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import open3d as o3d
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.export import read_glb_document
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
                                 "values": f["camera_transform"]["values"]},
            "intrinsics": {"rows": 3, "columns": 3, "convention": "pixel", "values": room.K.tolist()},
            "image_width": room.W, "image_height": room.H,
            "tracking_state": "normal", "orientation": "landscape_right",
        }
        r = client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [meta]})},
                        files=[("files", (f"{fid}.jpg", (images / f"{fid}.jpg").read_bytes(), "image/jpeg"))])
        assert r.status_code == 200, r.text


def test_job_runs_the_whole_pipeline_and_completes_with_glb_and_result(dataset, tmp_path):  # noqa: F811
    _, images, frames, _ = dataset
    settings = replace(Settings(), data_dir=tmp_path)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)

    bad = client.post(f"/scans/{scan_id}/process", json={"parameters": {"nope": 1}})
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_JOB_PARAMETERS"

    job = client.post(f"/scans/{scan_id}/process",
                      json={"parameters": {"run_mvs": False, "model_mode": "detail"}}).json()
    store = JobStore(settings.db_path)
    assert run_once(store, settings, colmap_pipeline) is True

    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["processing_status"] == "COMPLETED" and done["error"] is None
    assert "imágenes registradas" in done["log"]

    result = json.loads((Path(settings.scan_dir(scan_id)) / "jobs" / job["job_id"] / "colmap"
                         / "colmap_result.json").read_text())
    assert result["sfm"]["registered_count"] >= 22 and result["mvs"]["status"] == "skipped"

    # Escala (006c) y geometría (009): sin referencia queda sin escala, pero la
    # habitación sintética (4 x 2,5 x 5 m) se orienta y se descompone en planos.
    job_dir = Path(settings.scan_dir(scan_id)) / "jobs" / job["job_id"]
    assert json.loads((job_dir / "scale.json").read_text())["scale_source"] == "unscaled"
    geometry = json.loads((job_dir / "geometry" / "geometry.json").read_text())
    kinds = [s["kind"] for s in geometry["spatial_result"]["surfaces"]]
    assert kinds.count("wall") == 4
    # Las cámaras de la habitación sintética miran hacia fuera sin ver suelo ni techo:
    # se avisa en vez de inventarlos.
    assert {"NO_FLOOR_DETECTED", "NO_CEILING_DETECTED"} <= {w["code"] for w in geometry["warnings"]}
    lengths = sorted(w["length"] for w in geometry["dimensions"]["wall_lengths"])
    assert lengths[2] / lengths[1] == pytest.approx(5 / 4, rel=0.03)   # paredes de 5 y 4 m, en unidades COLMAP
    assert geometry["quality"]["gravity_spread"]["max_deg"] < 1.0
    # Mediciones (010): sin escala se conservan, etiquetadas y en unidades arbitrarias.
    served = client.get(f"/scans/{scan_id}/measurements").json()
    assert served["metric_status"] == "unscaled"
    assert [m["type"] for m in served["measurements"]].count("length") == 4
    assert all(m["unit"] == "arbitrary_unit" and m["value_m"] is None and m["metric_status"] == "unscaled"
               for m in served["measurements"])
    assert (job_dir / "measurements.json").is_file()

    # GLB y result.json (011): el job queda COMPLETED con artefactos locales.
    models = client.get(f"/scans/{scan_id}/models").json()
    assert [a["name"] for a in models["artifacts"]] == ["model.glb", "result.json"]
    assert models["publication_status"] == "NOT_PUBLISHED"       # R2 no está configurado en la prueba
    document, binary = read_glb_document(job_dir / "output" / "model.glb")
    assert document["asset"]["extras"]["unit"] == "arbitrary_unit"
    assert document["asset"]["extras"]["metric_status"] == "unscaled"
    assert document["meshes"][0]["primitives"][0]["mode"] == 4
    mesh = o3d.io.read_triangle_mesh(str(job_dir / "output" / "model.glb"))
    assert len(mesh.triangles) > 100
    result = json.loads((job_dir / "output" / "result.json").read_text())
    assert (result["scale_source"], result["metric_status"], result["processing_status"]) == \
        ("unscaled", "unscaled", "COMPLETED")
    assert result["model"]["storage_key"] == f"scans/{scan_id}/model.glb"
    assert result["spatial_result"]["coordinate_system"]["unit"] == "arbitrary_unit"
    assert len(result["measurements"]) == len(served["measurements"])
    assert client.get(f"/scans/{scan_id}").json()["processing_status"] == "COMPLETED"
    assert (job_dir / "geometry" / "cloud.ply").is_file() and (job_dir / "geometry" / "mesh.ply").is_file()
    assert "Geometría:" in done["log"]
    assert geometry["spatial_result"]["coordinate_system"]["unit"] == "arbitrary_unit"


def test_structure_is_the_default_mode_and_skips_mvs_and_the_mesh(dataset, tmp_path):  # noqa: F811
    _, images, frames, _ = dataset
    settings = replace(Settings(), data_dir=tmp_path)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)
    job = client.post(f"/scans/{scan_id}/process").json()          # sin parámetros: modo por defecto
    assert run_once(JobStore(settings.db_path), settings, colmap_pipeline) is True

    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["processing_status"] == "COMPLETED" and done["error"] is None
    assert "Modo del modelo: structure (sin MVS" in done["log"]
    job_dir = Path(settings.scan_dir(scan_id)) / "jobs" / job["job_id"]
    result_colmap = json.loads((job_dir / "colmap" / "colmap_result.json").read_text())
    assert result_colmap["mvs"]["status"] == "skipped"
    assert not (job_dir / "geometry" / "mesh.ply").exists()         # sin malla de Poisson
    geometry = json.loads((job_dir / "geometry" / "geometry.json").read_text())
    assert geometry["quality"]["cloud_source"] == "sparse"
    assert "DENSE_CLOUD_NOT_AVAILABLE" not in {w["code"] for w in geometry["warnings"]}   # esperado, no es un aviso

    document, _ = read_glb_document(job_dir / "output" / "model.glb")
    assert [n["name"] for n in document["nodes"]] == ["structure"]
    assert document["asset"]["extras"]["model_mode"] == "structure"
    assert document["materials"][-1]["doubleSided"] is False        # se ve desde dentro
    result = json.loads((job_dir / "output" / "result.json").read_text())
    assert result["model"]["mode"] == "structure" and result["model"]["layers"] == ["structure"]


def test_align_walls_switch_sets_the_axis_alignment_tolerance():
    from scanit.worker import geometry_settings
    settings = replace(Settings(), shell_orthogonalize_deg=0.0, shell_align_switch_deg=20.0)
    assert geometry_settings(settings, {}) is settings                                       # sin parámetro: el servidor
    assert geometry_settings(settings, {"model_mode": "both"}).shell_orthogonalize_deg == 0.0
    assert geometry_settings(settings, {"align_walls": True}).shell_orthogonalize_deg == 20.0
    on_by_default = replace(settings, shell_orthogonalize_deg=15.0)
    assert geometry_settings(on_by_default, {"align_walls": False}).shell_orthogonalize_deg == 0.0   # el interruptor manda
    assert geometry_settings(on_by_default, {}).shell_orthogonalize_deg == 15.0
    assert geometry_settings(on_by_default, {"room_shape": "rectangular"}).shell_orthogonalize_deg == 20.0
    for shape in ("auto", "irregular"):
        assert geometry_settings(on_by_default, {"room_shape": shape, "align_walls": True}).shell_orthogonalize_deg == 0.0


def test_invalid_model_mode_is_rejected_when_creating_the_job(dataset, tmp_path):  # noqa: F811
    _, images, frames, _ = dataset
    client = TestClient(create_app(replace(Settings(), data_dir=tmp_path)))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)
    bad = client.post(f"/scans/{scan_id}/process", json={"parameters": {"model_mode": "todo"}})
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_JOB_PARAMETERS"
    assert "model_mode" in bad.json()["message"]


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
    job = client.post(f"/scans/{scan_id}/process", json={"parameters": {"model_mode": "detail"}}).json()  # MVS activo
    run_once(JobStore(settings.db_path), settings, colmap_pipeline)
    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["error"]["error_code"] == "MVS_CUDA_UNAVAILABLE"
    assert done["processing_status"] == "FAILED"


def test_inconsistent_orientation_stops_before_mvs(dataset, tmp_path, monkeypatch):  # noqa: F811
    def unexpected_mvs(*args, **kwargs):
        pytest.fail("MVS se inició antes de validar la orientación")

    monkeypatch.setattr("scanit.colmap.run_mvs", unexpected_mvs)
    _, images, frames, _ = dataset
    settings = replace(Settings(), data_dir=tmp_path, gravity_max_mean_spread_deg=0.0)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload_all(client, scan_id, images, frames)

    response = client.post(f"/scans/{scan_id}/process", json={"parameters": {"model_mode": "both"}})
    job_id = response.json()["job_id"]
    run_once(JobStore(settings.db_path), settings, colmap_pipeline)

    done = client.get(f"/scans/{scan_id}/jobs/{job_id}").json()
    assert done["processing_status"] == "FAILED"
    assert done["stage"] == "sfm"
    assert done["error"]["error_code"] == "GRAVITY_INCONSISTENT"
    assert (settings.scan_dir(scan_id) / "jobs" / job_id / "colmap" / "poses.json").is_file()
