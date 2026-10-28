"""Contrato entre la app iOS (Task 006d) y el backend.

No se puede compilar Swift en este entorno, así que estas pruebas fijan lo que
el código Swift de `ScanIt/Sources/ScanIt/Networking` envía y espera:

* el cuerpo `multipart/form-data` que arma `FrameBatchMultipart` (mismo diseño
  de bytes, nombres de campo y `\\r\\n`);
* la conversión column-major → filas de `FrameMatrix.rows`;
* los cuerpos JSON de `createScan` y `putMetricReference`;
* las claves que decodifican `ScanResponse`, `FrameBatchResponse`,
  `JobResponse`, `MeasurementsResponse` y `ModelsResponse`.

Si cambia el Swift o el backend, hay que actualizar ambos lados.
"""

import json
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.measurements import build_measurements
from scanit.statuses import CalibrationStatus as C
from scanit.statuses import ScaleSource as S
from scanit.store import JobStore

from .test_measurements import room
from .test_reference_check import WIDE, make_scan, metadata, render

UUID_A = "8B0F3C52-6D2E-4A71-9E43-0C1D2E3F4A5B"       # `UUID().uuidString` es mayúsculas


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path, min_process_frames=1)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), raise_server_exceptions=False)


def swift_rows(column_major, order):
    """`FrameMatrix.rows`: elemento (r, c) en `flat[c * order + r]`."""
    return [[float(column_major[c * order + r]) for c in range(order)] for r in range(order)]


def swift_frame_payload(frame_id, camera_columns, intrinsics_columns, width, height):
    """`FrameMetadataPayload` codificado con sus `CodingKeys`."""
    return {
        "frame_id": frame_id, "file": f"frames/{frame_id}.jpg", "timestamp": 12.5,
        "camera_transform": {"rows": 4, "columns": 4, "values": swift_rows(camera_columns, 4),
                             "convention": "arkit-camera-to-world"},
        "intrinsics": {"rows": 3, "columns": 3, "values": swift_rows(intrinsics_columns, 3), "convention": "pixel"},
        "image_width": width, "image_height": height, "tracking_state": "normal",
        "orientation": "landscape_right", "zone": "wall_3",
        "quality": {"blur_variance": 123.4, "mean_luma": 110.0},
    }


def swift_multipart(payloads, jpegs, boundary="scanit-" + UUID_A):
    """`FrameBatchMultipart.init`, byte a byte."""
    body = b""
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="metadata"\r\n'
    body += b"Content-Type: application/json\r\n\r\n"
    body += json.dumps({"frames": payloads}).encode() + b"\r\n"
    for payload, jpeg in zip(payloads, jpegs):
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="files"; filename="{payload["frame_id"]}.jpg"\r\n'.encode()
        body += b"Content-Type: image/jpeg\r\n\r\n"
        body += jpeg + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def test_column_major_matrices_become_rows():
    # simd_float4x4 con traslación (1, 2, 3): la 4.ª columna es [1, 2, 3, 1].
    columns = [1, 0, 0, 0,  0, 1, 0, 0,  0, 0, 1, 0,  1, 2, 3, 1]
    assert swift_rows(columns, 4) == [[1, 0, 0, 1], [0, 1, 0, 2], [0, 0, 1, 3], [0, 0, 0, 1]]
    # simd_float3x3 de intrínsecos: columnas (fx,0,0), (0,fy,0), (cx,cy,1).
    k = [1500, 0, 0,  0, 1500, 0,  960, 720, 1]
    assert swift_rows(k, 3) == [[1500, 0, 960], [0, 1500, 720], [0, 0, 1]]


def test_swift_multipart_batch_is_accepted_and_resumable(client, settings):
    created = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5",
                                          "capture_method": "photogrammetry"})
    assert created.status_code == 201
    scan_id = created.json()["scan_id"]

    camera = [1, 0, 0, 0,  0, 1, 0, 0,  0, 0, 1, 0,  0.5, 1.4, -0.25, 1]
    intrinsics = [1500, 0, 0,  0, 1500, 0,  960, 720, 1]
    ids = [UUID_A, UUID_A.replace("8B0F", "9C1A")]
    payloads = [swift_frame_payload(i, camera, intrinsics, 1920, 1440) for i in ids]
    jpegs = [render((0.0, 1.5, 0.0), (0, 1)) for _ in ids]
    body, content_type = swift_multipart(payloads, jpegs)

    first = client.post(f"/scans/{scan_id}/frames", content=body, headers={"Content-Type": content_type})
    assert first.status_code == 200, first.text
    assert first.json()["accepted"] == ids and first.json()["already_received"] == []

    # Reanudar tras un corte: reenviar el mismo lote no duplica (`already_received`).
    again = client.post(f"/scans/{scan_id}/frames", content=body, headers={"Content-Type": content_type})
    assert again.status_code == 200 and again.json()["accepted"] == []
    assert again.json()["already_received"] == ids and again.json()["frame_count"] == 2

    stored = JobStore(settings.db_path).frame_metadata(scan_id)
    assert stored[0]["camera_transform"]["values"][0][3] == 0.5      # traslación en la 4.ª columna
    assert np.allclose(stored[0]["intrinsics"]["values"], [[1500, 0, 960], [0, 1500, 720], [0, 0, 1]])
    assert set(client.get(f"/scans/{scan_id}").json()["received_frame_ids"]) == set(ids)


def test_put_metric_reference_body_as_encoded_by_swift(client):
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    body = {"decision": "use_reference",
            "board": {"board_id": "scanit-v1", "marker_type": "aruco", "dictionary": "DICT_4X4_50",
                      "marker_ids": [0, 1]},
            "known_dimensions": {"printed_marker_side_m": 0.1, "marker_separation_m": 1.0}}
    assert client.put(f"/scans/{scan_id}/metric-reference", json=body).status_code == 200
    deferred = client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    assert deferred.status_code == 200


def has(body, keys):
    missing = [k for k in keys if k not in body]
    assert not missing, f"faltan claves que decodifica la app: {missing}"


def test_responses_contain_every_key_the_swift_models_decode(client, settings):
    scan_id = make_scan(client, WIDE)

    scan = client.get(f"/scans/{scan_id}").json()                                   # ScanResponse
    has(scan, ["scan_id", "scale_source", "calibration_status", "metric_status", "processing_status",
               "publication_status", "frame_count", "received_frame_ids", "latest_job"])

    batch = client.post(f"/scans/{scan_id}/frames", content=b"", headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert batch.status_code == 400                                                 # error explícito, no 500

    check = client.post(f"/scans/{scan_id}/metric-reference/check").json()          # ReferenceCheckResponse
    has(check, ["scan_id", "sufficient", "calibration_status", "scale_source", "metric_status", "frames_checked",
                "frames_with_detections", "markers", "scale_evidence", "reasons"])
    has(check["markers"][0], ["marker_id", "observation_count", "frame_count", "view_angle_spread_deg",
                              "position_rms_m"])
    has(check["scale_evidence"], ["known_separation_m", "estimated_separation_m", "relative_difference", "consistent"])

    job = client.post(f"/scans/{scan_id}/process")                                  # JobResponse
    assert job.status_code == 202
    has(job.json(), ["job_id", "scan_id", "processing_status", "stage", "error", "log"])

    store = JobStore(settings.db_path)
    job_id = job.json()["job_id"]
    store.claim_next_job()
    store.fail_job(job_id, "PIPELINE_NOT_IMPLEMENTED", "texto")
    failed = client.get(f"/scans/{scan_id}/jobs/{job_id}").json()
    has(failed["error"], ["error_code", "message"])

    # Job completado: /models y /measurements con error aplicado.
    other = make_scan(client, WIDE)
    other_job = client.post(f"/scans/{other}/process").json()["job_id"]
    store.claim_next_job()
    store.save_scale_result(other, other_job, {}, S.ARUCO_SCAN, C.VALIDATED)
    store.replace_measurements(other, build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED))
    store.complete_job(other_job, [])
    client.post(f"/scans/{other}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})

    models = client.get(f"/scans/{other}/models").json()                            # ModelsResponse
    has(models, ["scan_id", "publication_status", "job_id", "artifacts"])
    measurements = client.get(f"/scans/{other}/measurements").json()                # MeasurementsResponse
    has(measurements, ["scan_id", "scale_source", "calibration_status", "metric_status", "measurements"])
    height = next(m for m in measurements["measurements"] if m["measurement_id"] == "room-height")
    has(height, ["measurement_id", "type", "label", "value", "unit", "value_m", "metric_status", "confidence",
                 "warnings", "m_real", "absolute_error_m", "relative_error_percent", "error_status"])
    assert height["absolute_error_m"] == pytest.approx(0.1)
    has(height["warnings"][0] if height["warnings"] else {"code": 0, "message": 0}, ["code", "message"])

    # Medición sin escala: los campos opcionales llegan como null (la app los decodifica como Optional).
    unscaled_scan = make_scan(client, WIDE)
    store.replace_measurements(unscaled_scan, build_measurements(room("arbitrary_unit"), S.UNSCALED, C.UNCALIBRATED))
    client.post(f"/scans/{unscaled_scan}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    row = next(m for m in client.get(f"/scans/{unscaled_scan}/measurements").json()["measurements"]
               if m["measurement_id"] == "room-height")
    assert row["value_m"] is None and row["absolute_error_m"] is None and row["m_real"] == 2.4
    assert row["warnings"][0]["code"] == "NO_METRIC_SCALE"


def test_processing_while_job_active_reports_a_job_the_app_can_reuse(client):
    # La app consulta `latest_job` antes de crear un job (reanudación): tras un POST /process existe.
    scan_id = make_scan(client, WIDE)
    assert client.get(f"/scans/{scan_id}").json()["latest_job"] is None
    job = client.post(f"/scans/{scan_id}/process").json()
    assert client.get(f"/scans/{scan_id}").json()["latest_job"]["job_id"] == job["job_id"]
    assert client.post(f"/scans/{scan_id}/process").json()["error_code"] == "JOB_ALREADY_EXISTS"


def test_m_real_registration_as_the_app_sends_and_decodes_it(client, settings):
    """Task 016: `addMeasurementReference` (Swift) → `POST /measurement-references`."""
    store = JobStore(settings.db_path)
    scan_id = make_scan(client, WIDE)
    store.save_scale_result(scan_id, "job-x", {}, S.ARUCO_SCAN, C.VALIDATED)
    store.replace_measurements(scan_id, build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED))

    body = {"measurement_id": "wall-1-length", "m_real": 3.95}          # `note` nil: Swift no lo codifica
    r = client.post(f"/scans/{scan_id}/measurement-references", json=body)
    assert r.status_code == 201
    has(r.json(), ["reference_id", "measurement_id", "m_real", "note", "created_at"])   # MeasurementReferenceResponse
    assert r.json()["m_real"] == 3.95 and r.json()["note"] is None

    # Tras registrarla, la app vuelve a pedir las mediciones y ya traen el error calculado.
    wall = next(m for m in client.get(f"/scans/{scan_id}/measurements").json()["measurements"]
                if m["measurement_id"] == "wall-1-length")
    assert wall["error_status"] == "computed" and wall["absolute_error_m"] == pytest.approx(0.05)

    # Lo que `MRealInput.parseMeters` rechaza, el backend también (0, negativos, no numéricos).
    for invalid in (0, -1, "tres"):
        bad = client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "wall-1-length", "m_real": invalid})
        assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_REQUEST"
    assert client.post("/scans/nope/measurement-references", json=body).status_code == 404
