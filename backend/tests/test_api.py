import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.statuses import CalibrationStatus, MetricStatus, ScaleSource, derive_metric_status
from scanit.store import JobStore
from scanit.worker import run_once, unimplemented_pipeline

JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-body"


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path, min_process_frames=2, max_frames_per_batch=3)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), raise_server_exceptions=False)


def frame(fid):
    return {
        "frame_id": fid,
        "file": f"frames/{fid}.jpg",
        "timestamp": 1.5,
        "camera_transform": {"rows": 4, "columns": 4, "convention": "arkit-camera-to-world",
                             "values": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
        "intrinsics": {"rows": 3, "columns": 3, "convention": "pixel",
                       "values": [[1500, 0, 960], [0, 1500, 720], [0, 0, 1]]},
        "image_width": 1920, "image_height": 1440,
        "tracking_state": "normal", "orientation": "landscape_right",
    }


def upload(client, scan_id, fids, content=JPEG, names=None):
    files = [("files", (n, content, "image/jpeg")) for n in (names or [f"{f}.jpg" for f in fids])]
    return client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [frame(f) for f in fids]})},
                       files=files)


def new_scan(client):
    r = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"})
    assert r.status_code == 201
    return r.json()["scan_id"]


def test_create_and_get_scan_has_independent_statuses(client):
    scan_id = new_scan(client)
    body = client.get(f"/scans/{scan_id}").json()
    assert body["calibration_status"] == "PENDING_REFERENCE"
    assert body["processing_status"] is None
    assert body["publication_status"] == "NOT_PUBLISHED"
    assert body["scale_source"] == "unscaled" and body["metric_status"] == "unscaled"
    assert body["frame_count"] == 0


def test_unknown_scan_is_explicit_404(client):
    r = client.get("/scans/nope")
    assert r.status_code == 404 and r.json()["error_code"] == "SCAN_NOT_FOUND"


def test_invalid_body_is_400_with_error_code(client):
    r = client.post("/scans", json={"device_model": "x"})
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_REQUEST"


def test_frames_in_batches_and_retry_is_idempotent(client, settings):
    scan_id = new_scan(client)
    r = upload(client, scan_id, ["frame-000001", "frame-000002"])
    assert r.status_code == 200 and r.json()["accepted"] == ["frame-000001", "frame-000002"]
    r = upload(client, scan_id, ["frame-000002", "frame-000003"])
    body = r.json()
    assert body["accepted"] == ["frame-000003"] and body["already_received"] == ["frame-000002"]
    assert body["frame_count"] == 3
    assert (settings.scan_dir(scan_id) / "frames" / "frame-000003.jpg").read_bytes() == JPEG
    assert client.get(f"/scans/{scan_id}").json()["received_frame_ids"] == [
        "frame-000001", "frame-000002", "frame-000003"]


def test_same_frame_id_with_other_content_conflicts(client):
    scan_id = new_scan(client)
    upload(client, scan_id, ["frame-000001"])
    r = upload(client, scan_id, ["frame-000001"], content=JPEG + b"x")
    assert r.status_code == 409 and r.json()["error_code"] == "FRAME_CONFLICT"


@pytest.mark.parametrize("kwargs,code", [
    ({"content": b"not a jpeg"}, "INVALID_IMAGE"),
    ({"names": ["other.jpg"]}, "FRAME_FILES_MISMATCH"),
])
def test_invalid_frame_uploads_are_rejected(client, kwargs, code):
    scan_id = new_scan(client)
    r = upload(client, scan_id, ["frame-000001"], **kwargs)
    assert r.status_code == 400 and r.json()["error_code"] == code
    assert client.get(f"/scans/{scan_id}").json()["frame_count"] == 0


def test_batch_limit_and_bad_metadata(client):
    scan_id = new_scan(client)
    r = upload(client, scan_id, [f"f{i}" for i in range(4)])
    assert r.json()["error_code"] == "BATCH_TOO_LARGE"
    bad = frame("f1")
    bad["camera_transform"]["convention"] = "colmap"
    r = client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [bad]})},
                    files=[("files", ("f1.jpg", JPEG, "image/jpeg"))])
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_FRAME_METADATA"


REFERENCE = {
    "decision": "use_reference",
    "board": {"board_id": "scanit-v1", "marker_type": "aruco", "dictionary": "DICT_4X4_50", "marker_ids": [0, 1]},
    "known_dimensions": {"printed_marker_side_m": 0.1, "marker_separation_m": 1.0},
}


def test_metric_reference_use_and_defer(client):
    scan_id = new_scan(client)
    r = client.put(f"/scans/{scan_id}/metric-reference", json=REFERENCE)
    assert r.status_code == 200 and r.json()["calibration_status"] == "PENDING_REFERENCE"
    assert r.json()["metric_reference"]["decision"] == "use_reference"
    r = client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    assert r.json()["calibration_status"] == "UNCALIBRATED" and r.json()["metric_status"] == "unscaled"


@pytest.mark.parametrize("mutate,code", [
    (lambda b: b.pop("board"), "INVALID_METRIC_REFERENCE"),
    (lambda b: b["board"].update(dictionary="DICT_6X6_250"), "UNSUPPORTED_ARUCO_DICTIONARY"),
    (lambda b: b["known_dimensions"].update(printed_marker_side_m=5.0), "MARKER_SIDE_OUT_OF_RANGE"),
    (lambda b: b["known_dimensions"].update(marker_separation_m=0.01), "MARKER_SEPARATION_OUT_OF_RANGE"),
])
def test_invalid_metric_reference(client, mutate, code):
    scan_id = new_scan(client)
    body = json.loads(json.dumps(REFERENCE))
    mutate(body)
    r = client.put(f"/scans/{scan_id}/metric-reference", json=body)
    assert r.status_code == 400 and r.json()["error_code"] == code


def test_defer_rejects_dimensions(client):
    scan_id = new_scan(client)
    r = client.put(f"/scans/{scan_id}/metric-reference", json={**REFERENCE, "decision": "defer_reference"})
    assert r.status_code == 400


def test_process_preconditions(client):
    scan_id = new_scan(client)
    r = client.post(f"/scans/{scan_id}/process")
    assert r.status_code == 409 and r.json()["error_code"] == "METRIC_REFERENCE_NOT_SET"
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    r = client.post(f"/scans/{scan_id}/process")
    assert r.status_code == 409 and r.json()["error_code"] == "INSUFFICIENT_FRAMES"


def test_job_queued_then_picked_up_by_worker_and_fails_explicitly(client, settings):
    scan_id = new_scan(client)
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload(client, scan_id, ["frame-000001", "frame-000002"])

    r = client.post(f"/scans/{scan_id}/process", json={"parameters": {"sfm_max_image_size": 1600}})
    assert r.status_code == 202
    job = r.json()
    assert job["processing_status"] == "QUEUED" and job["parameters"] == {"sfm_max_image_size": 1600}
    assert client.post(f"/scans/{scan_id}/process").json()["error_code"] == "JOB_ALREADY_EXISTS"
    assert upload(client, scan_id, ["frame-000003"]).json()["error_code"] == "SCAN_LOCKED"

    store = JobStore(settings.db_path)
    assert run_once(store, settings, unimplemented_pipeline) is True
    assert run_once(store, settings, unimplemented_pipeline) is False

    done = client.get(f"/scans/{scan_id}/jobs/{job['job_id']}").json()
    assert done["processing_status"] == "FAILED"
    assert done["error"]["error_code"] == "PIPELINE_NOT_IMPLEMENTED"
    assert done["started_at"] and done["finished_at"]
    scan = client.get(f"/scans/{scan_id}").json()
    # calibration_status y processing_status son independientes.
    assert scan["processing_status"] == "FAILED" and scan["calibration_status"] == "UNCALIBRATED"
    # Tras un fallo se puede reintentar.
    assert client.post(f"/scans/{scan_id}/process").status_code == 202


def test_job_of_other_scan_is_404(client):
    a, b = new_scan(client), new_scan(client)
    client.put(f"/scans/{a}/metric-reference", json={"decision": "defer_reference"})
    upload(client, a, ["frame-000001", "frame-000002"])
    job = client.post(f"/scans/{a}/process").json()
    assert client.get(f"/scans/{b}/jobs/{job['job_id']}").status_code == 404


def test_interrupted_jobs_are_failed_on_worker_start(client, settings):
    scan_id = new_scan(client)
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    upload(client, scan_id, ["frame-000001", "frame-000002"])
    job = client.post(f"/scans/{scan_id}/process").json()
    store = JobStore(settings.db_path)
    store.claim_next_job()
    assert store.fail_interrupted_jobs() == [job["job_id"]]
    assert store.get_job(job["job_id"])["error"]["error_code"] == "WORKER_INTERRUPTED"


def test_measurement_references_and_measurements(client):
    scan_id = new_scan(client)
    assert client.get(f"/scans/{scan_id}/measurements").json()["measurements"] == []
    r = client.post(f"/scans/{scan_id}/measurement-references",
                    json={"measurement_id": "wall-1-length", "m_real": 3.2})
    assert r.status_code == 201 and r.json()["m_real"] == 3.2
    assert client.post(f"/scans/{scan_id}/measurement-references",
                       json={"measurement_id": "x", "m_real": -1}).status_code == 400
    refs = client.get(f"/scans/{scan_id}/measurements").json()["references"]
    assert [x["measurement_id"] for x in refs] == ["wall-1-length"]


def test_models_not_ready(client):
    scan_id = new_scan(client)
    r = client.get(f"/scans/{scan_id}/models")
    assert r.status_code == 404 and r.json()["error_code"] == "MODEL_NOT_READY"


def test_openapi_is_served(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/scans/{scan_id}/metric-reference" in paths and "/scans/{scan_id}/models" in paths
    assert not any("roomplan" in p for p in paths)
    assert client.get("/docs").status_code == 200


@pytest.mark.parametrize("source,status,expected", [
    (ScaleSource.ARUCO_SCAN, CalibrationStatus.VALIDATED, MetricStatus.VALIDATED),
    (ScaleSource.ARUCO_SCAN, CalibrationStatus.REFERENCE_DETECTED, MetricStatus.APPROXIMATE),
    (ScaleSource.ARKIT_ESTIMATED, CalibrationStatus.UNCALIBRATED, MetricStatus.APPROXIMATE),
    (ScaleSource.UNSCALED, CalibrationStatus.UNCALIBRATED, MetricStatus.UNSCALED),
    (ScaleSource.UNSCALED, CalibrationStatus.PENDING_REFERENCE, MetricStatus.UNSCALED),
    (ScaleSource.ARUCO_SCAN, CalibrationStatus.INVALID, MetricStatus.UNSCALED),
    (ScaleSource.ARKIT_ESTIMATED, CalibrationStatus.INVALID, MetricStatus.UNSCALED),
])
def test_derive_metric_status(source, status, expected):
    assert derive_metric_status(source, status) == expected


def test_health_confirms_the_api_is_up(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "scanit-api", "version": "0.1.0"}


def test_health_fails_explicitly_when_the_database_is_unreachable(client, settings):
    client.app.state.store.db_path = settings.data_dir / "no-such-dir" / "x.sqlite3"
    r = client.get("/health")
    assert r.status_code == 500 and r.json()["error_code"] == "INTERNAL_ERROR"
