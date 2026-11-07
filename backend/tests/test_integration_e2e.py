"""Integración extremo a extremo del backend (Task 016).

Un "iPhone simulado" (la habitación sintética con la referencia ArUco, vista con poses ARKit) recorre
EL MISMO camino que la app: crea el escaneo, registra la referencia, sube los frames por lotes,
comprueba la referencia, crea el job y consulta su estado; el worker ejecuta COLMAP **real**, estima la
escala con los marcadores, procesa con Open3D, calcula mediciones, genera el GLB y `result.json` y los
publica en un R2 simulado (`boto3` real contra `moto`). Después se registra `M_real`, se comprueba el
error y se descargan los artefactos con las URLs prefirmadas.

Limitaciones que esta prueba NO cubre (requieren iPhone y servicios reales): la captura con ARKit, la
red local, R2 real y el MVS (la build de COLMAP instalada no tiene CUDA, así que la malla sale de la nube
dispersa)."""

import json
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path

import boto3
import cv2
import numpy as np
import open3d as o3d
import pytest
import requests
from fastapi.testclient import TestClient
from moto import mock_aws

from scanit.app import create_app
from scanit.config import Settings
from scanit.publication import R2Storage
from scanit.store import JobStore
from scanit.worker import colmap_pipeline, run_once

from . import synthetic_room as room

pytestmark = pytest.mark.skipif(shutil.which("colmap") is None, reason="COLMAP no instalado")

ENDPOINT = "https://0123456789abcdef.r2.cloudflarestorage.com"
BUCKET = "scanit-private"
TRUE_LENGTHS = (4.0, 5.0)          # paredes de la habitación sintética (m)
TRUE_HEIGHT = 2.5
BATCH = 10


def frame_metadata(frame_id, timestamp, transform):
    return {
        "frame_id": frame_id, "file": f"frames/{frame_id}.jpg", "timestamp": timestamp,
        "camera_transform": {"rows": 4, "columns": 4, "convention": "arkit-camera-to-world", "values": transform.tolist()},
        "intrinsics": {"rows": 3, "columns": 3, "convention": "pixel", "values": room.K.tolist()},
        "image_width": room.W, "image_height": room.H, "tracking_state": "normal", "orientation": "landscape_right",
    }


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    """Los frames que "captura" el iPhone simulado: JPEG y metadatos con la pose ARKit."""
    folder = tmp_path_factory.mktemp("captured")
    frames = []
    for i, (position, yaw, pitch) in enumerate(room.integration_walk()):
        image, transform = room.render(position, yaw, pitch, markers=True)
        frame_id = f"frame-{i:06d}"
        cv2.imwrite(str(folder / f"{frame_id}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
        frames.append((frame_metadata(frame_id, i * 0.2, transform), folder / f"{frame_id}.jpg"))
    return frames


@pytest.fixture(scope="module")
def run(captured, tmp_path_factory):
    """Ejecuta el flujo completo una vez y devuelve todo lo observado."""
    patch = pytest.MonkeyPatch()
    patch.setenv("MOTO_S3_CUSTOM_ENDPOINTS", ENDPOINT)
    mock = mock_aws()
    mock.start()
    try:
        boto3.client("s3", region_name="us-east-1", endpoint_url=ENDPOINT, aws_access_key_id="k",
                     aws_secret_access_key="s").create_bucket(Bucket=BUCKET)
        storage = R2Storage(BUCKET, ENDPOINT, "k", "s")

        # La nube dispersa del SfM tiene pocos puntos en suelo y techo (solo se ven desde las vistas inclinadas):
        # se baja el umbral de inliers por plano, que es configurable. Con MVS denso no haría falta.
        settings = replace(Settings(), data_dir=tmp_path_factory.mktemp("data"), min_process_frames=10,
                           plane_min_inlier_ratio=0.006,
                           r2_bucket=BUCKET, r2_endpoint=ENDPOINT, r2_access_key_id="k", r2_secret_access_key="s")
        client = TestClient(create_app(settings, storage), raise_server_exceptions=False)
        store = JobStore(settings.db_path)

        # 1-2. Sesión y referencia métrica.
        scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
        reference = {"decision": "use_reference",
                     "board": {"board_id": "scanit-v1", "marker_type": "aruco", "dictionary": "DICT_4X4_50", "marker_ids": [0, 1]},
                     "known_dimensions": {"printed_marker_side_m": room.MARKER_SIDE, "marker_separation_m": room.MARKER_SEPARATION}}
        assert client.put(f"/scans/{scan_id}/metric-reference", json=reference).status_code == 200

        # 5. Subida por lotes, como la app (10 frames por petición).
        for start in range(0, len(captured), BATCH):
            batch = captured[start:start + BATCH]
            files = [("files", (f"{meta['frame_id']}.jpg", path.read_bytes(), "image/jpeg")) for meta, path in batch]
            r = client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [m for m, _ in batch]})}, files=files)
            assert r.status_code == 200, r.text

        check = client.post(f"/scans/{scan_id}/metric-reference/check").json()

        # 6. Job (responde de inmediato) y worker en paralelo.
        started = time.perf_counter()
        job = client.post(f"/scans/{scan_id}/process", json={"parameters": {"run_mvs": False, "model_mode": "both"}})
        create_job_seconds = time.perf_counter() - started
        job_id = job.json()["job_id"]

        worker_error = []

        def work():
            try:
                run_once(store, settings, colmap_pipeline, storage)
            except Exception as exc:  # noqa: BLE001
                worker_error.append(exc)

        worker = threading.Thread(target=work)
        worker.start()
        latencies, statuses = [], []
        while worker.is_alive():
            t0 = time.perf_counter()
            body = client.get(f"/scans/{scan_id}/jobs/{job_id}").json()
            client.get(f"/scans/{scan_id}")
            latencies.append(time.perf_counter() - t0)
            statuses.append((body["processing_status"], body["stage"]))
            time.sleep(0.4)
        worker.join()
        assert not worker_error, worker_error

        yield {"client": client, "store": store, "settings": settings, "storage": storage, "scan_id": scan_id,
               "job_id": job_id, "check": check, "latencies": latencies, "statuses": statuses,
               "create_job_seconds": create_job_seconds}
    finally:
        mock.stop()
        patch.undo()


def by_id(measurements):
    return {m["measurement_id"]: m for m in measurements}


def test_the_whole_flow_completes_and_the_api_stays_responsive_during_colmap(run):
    job = run["client"].get(f"/scans/{run['scan_id']}/jobs/{run['job_id']}").json()
    assert job["processing_status"] == "COMPLETED" and job["error"] is None, job["log"][-1500:]
    # La API responde de inmediato al crear el job y no se bloquea mientras COLMAP trabaja.
    assert run["create_job_seconds"] < 1.0
    assert len(run["latencies"]) >= 3 and max(run["latencies"]) < 1.0
    stages = {s for _, s in run["statuses"]}
    assert {"sfm"} <= stages or "RECONSTRUCTING" in {s for s, _ in run["statuses"]}
    assert any(status == "RECONSTRUCTING" for status, _ in run["statuses"])


def test_the_reference_is_detected_and_the_result_states_method_scale_and_metric_status(run):
    check = run["check"]
    assert check["sufficient"] is True and check["calibration_status"] == "REFERENCE_DETECTED"
    scan = run["client"].get(f"/scans/{run['scan_id']}").json()
    assert scan["scale_source"] == "aruco_scan"
    assert scan["metric_status"] in ("validated", "approximate")     # nunca "unscaled" con la referencia a la vista
    assert scan["calibration_status"] in ("VALIDATED", "REFERENCE_DETECTED")
    assert scan["publication_status"] == "PUBLISHED"
    assert scan["metric_status"] == "validated", scan                 # la referencia sintética cumple todos los criterios


def test_measurements_recover_the_real_room_dimensions(run):
    measurements = run["client"].get(f"/scans/{run['scan_id']}/measurements").json()
    assert measurements["metric_status"] == measurements["measurements"][0]["metric_status"]
    lengths = sorted(m["value_m"] for m in measurements["measurements"] if m["type"] == "length")
    assert len(lengths) == 4
    assert lengths[:2] == pytest.approx([TRUE_LENGTHS[0]] * 2, rel=0.08)
    assert lengths[2:] == pytest.approx([TRUE_LENGTHS[1]] * 2, rel=0.08)
    job_log = run["client"].get(f"/scans/{run['scan_id']}/jobs/{run['job_id']}").json()["log"]
    assert "room-height" in by_id(measurements["measurements"]), job_log[-2500:]
    height = by_id(measurements["measurements"])["room-height"]
    assert height["value_m"] == pytest.approx(TRUE_HEIGHT, rel=0.08)
    assert all(m["unit"] == "m" and m["value_m"] is not None for m in measurements["measurements"])


def test_registering_m_real_computes_and_republishes_the_error(run):
    client, scan_id, storage = run["client"], run["scan_id"], run["storage"]
    measurements = by_id(client.get(f"/scans/{scan_id}/measurements").json()["measurements"])
    truth = {}
    for measurement_id, m in measurements.items():
        if m["type"] == "length":
            truth[measurement_id] = min(TRUE_LENGTHS, key=lambda t: abs(t - m["value_m"]))
    truth["room-height"] = TRUE_HEIGHT
    for measurement_id, value in truth.items():
        r = client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": measurement_id, "m_real": value})
        assert r.status_code == 201, r.text

    after = by_id(client.get(f"/scans/{scan_id}/measurements").json()["measurements"])
    for measurement_id, value in truth.items():
        m = after[measurement_id]
        assert m["error_status"] == "computed" and m["m_real"] == value
        assert m["absolute_error_m"] == pytest.approx(abs(m["value_m"] - value))
        assert m["relative_error_percent"] == pytest.approx(abs(m["value_m"] - value) / value * 100)
        print(f"[e2e] {measurement_id}: M_scan={m['value_m']:.3f} m, M_real={value} m, "
              f"error={m['absolute_error_m']:.3f} m ({m['relative_error_percent']:.2f} %)")   # visible con -s
        assert m["relative_error_percent"] < 8.0                    # la sintética es limpia; esto no es un umbral formal

    # El backend regeneró y volvió a subir result.json con el error (segundo plano, ya ejecutado).
    models = client.get(f"/scans/{scan_id}/models").json()
    result_url = next(a["url"] for a in models["artifacts"] if a["name"] == "result.json")
    remote = requests.get(result_url, timeout=20).json()
    remote_height = by_id(remote["measurements"])["room-height"]
    assert remote_height["m_real"] == TRUE_HEIGHT and remote_height["error_status"] == "computed"
    assert storage is not None


def test_the_published_artifacts_can_be_downloaded_with_presigned_urls_and_are_consistent(run, tmp_path):
    client, scan_id = run["client"], run["scan_id"]
    models = client.get(f"/scans/{scan_id}/models").json()
    assert models["publication_status"] == "PUBLISHED" and models["publication_error"] is None
    artifacts = {a["name"]: a for a in models["artifacts"]}
    assert set(artifacts) == {"model.glb", "result.json"}
    for artifact in artifacts.values():
        assert artifact["storage_key"].startswith(f"scans/{scan_id}/") and artifact["url"].startswith("https://")

    glb = requests.get(artifacts["model.glb"]["url"], timeout=20).content
    assert len(glb) == artifacts["model.glb"]["size_bytes"]
    path = tmp_path / "model.glb"
    path.write_bytes(glb)
    mesh = o3d.io.read_triangle_mesh(str(path))
    assert len(mesh.triangles) > 100                                  # el modelo se abre
    layers = {n["name"] for n in json.loads(glb[20:20 + int.from_bytes(glb[12:16], "little")])["nodes"]}
    assert layers == {"structure", "detail"}                          # modo "both": las dos capas publicadas

    result = requests.get(artifacts["result.json"]["url"], timeout=20).json()
    assert result["capture_method"] == "photogrammetry"
    assert result["scale_source"] == "aruco_scan" and result["metric_status"] == "validated"
    assert result["publication_status"] == "PUBLISHED" and result["processing_status"] == "COMPLETED"
    assert result["spatial_result"]["coordinate_system"]["unit"] == "m"
    assert result["model"]["storage_key"] == artifacts["model.glb"]["storage_key"] and "url" not in result["model"]
    assert result["provenance"]["reconstruction"] == "colmap_sfm"
    assert {s["kind"] for s in result["spatial_result"]["surfaces"]} >= {"wall"}
    assert Path(run["settings"].scan_dir(scan_id) / "jobs" / run["job_id"] / "output" / "model.glb").is_file()
    assert np.isfinite(np.asarray(mesh.vertices)).all()
