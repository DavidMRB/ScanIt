"""Escala por referencia (Task 006c) con una escena sintética.

Se reutilizan los marcadores ArUco reales de `test_reference_check` (cámaras
ARKit, marcadores a 1,00 m de separación y 0,10 m de lado). Las poses de COLMAP
se fabrican con una similitud arbitraria (escala `S`, rotación y traslación)
aplicada al mundo ARKit, de modo que el factor esperado es exactamente `1 / S`.
"""

import json
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.scale import estimate_scale, quaternion_to_rotation, triangulate_marker
from scanit.statuses import CalibrationStatus as C
from scanit.store import JobStore
from scanit.worker import JobContext, scale_stage

from . import test_reference_check as ref
from .test_reference_check import WIDE, make_scan

S = 0.37                      # unidades de COLMAP por metro
YAW = np.radians(30)
RW = np.array([[np.cos(YAW), 0, np.sin(YAW)], [0, 1, 0], [-np.sin(YAW), 0, np.cos(YAW)]])
TW = np.array([0.7, -1.2, 2.0])
D = np.diag([1.0, -1.0, -1.0])


def rotation_to_quaternion(r):
    """Método de Shepperd: estable también para giros cercanos a 180°."""
    t = np.trace(r)
    if t > 0:
        s = 2 * np.sqrt(t + 1)
        q = [s / 4, (r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s]
    else:
        i = int(np.argmax(np.diag(r)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2 * np.sqrt(1 + r[i, i] - r[j, j] - r[k, k])
        v = [0.0, 0.0, 0.0]
        v[i] = s / 4
        v[j] = (r[j, i] + r[i, j]) / s
        v[k] = (r[k, i] + r[i, k]) / s
        q = [(r[k, j] - r[j, k]) / s, *v]
    return [float(x) for x in q]


def poses_for(positions):
    """`poses.json` como lo deja COLMAP: mundo-a-cámara OpenCV en el sistema
    escalado y rotado."""
    images = []
    for i, p in enumerate(positions):
        r_w2c = (RW @ D).T                      # las cámaras de test no giran (R_ark = I)
        center = S * RW @ np.array(p) + TW
        images.append({"frame_id": f"frame-{i:06d}", "qvec_wxyz": rotation_to_quaternion(r_w2c),
                       "tvec": (-r_w2c @ center).tolist()})
    k = ref.K
    return {"convention": "colmap-world-to-camera", "camera_model": "PINHOLE",
            "camera_params": [k[0, 0], k[1, 1], k[0, 2], k[1, 2]], "images": images}


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), raise_server_exceptions=False)


def estimate(client, settings, scan_id, positions=WIDE):
    store = JobStore(settings.db_path)
    scan = store.get_scan(scan_id)
    return estimate_scale(scan_id, scan["metric_reference"], poses_for(positions), store.frame_metadata(scan_id),
                          settings.scan_dir(scan_id) / "frames", settings)


def codes(result):
    return {r["code"] for r in result["reasons"]}


def test_quaternion_roundtrip():
    r = (RW @ D).T
    assert np.allclose(quaternion_to_rotation(rotation_to_quaternion(r)), r)


def test_consistent_reference_is_validated_with_the_true_factor(client, settings):
    scan_id = make_scan(client, WIDE)
    result = estimate(client, settings, scan_id)
    assert result["reasons"] == []
    assert result["scale_source"] == "aruco_scan"
    assert result["calibration_status"] == "VALIDATED" and result["metric_status"] == "validated"
    assert result["scale_factor"] == pytest.approx(1 / S, rel=0.03)
    assert result["scan_id"] == scan_id
    assert [m["frame_count"] for m in result["markers"]] == [5, 5]
    assert all(m["scale_from_side"] == pytest.approx(1 / S, rel=0.1) for m in result["markers"])


def test_missing_second_marker_is_rejected_not_invented(client, settings):
    scan_id = make_scan(client, WIDE, marker_ids=(0,))
    result = estimate(client, settings, scan_id)
    assert result["scale_factor"] is None and result["scale_source"] == "unscaled"
    assert result["calibration_status"] == "UNCALIBRATED" and result["metric_status"] == "unscaled"
    assert "MARKER_NOT_DETECTED" in codes(result)


def test_few_frames_gives_approximate_scale(client, settings):
    scan_id = make_scan(client, [WIDE[0], WIDE[4]])
    result = estimate(client, settings, scan_id, [WIDE[0], WIDE[4]])
    assert "MARKER_TOO_FEW_FRAMES" in codes(result)
    assert result["scale_source"] == "aruco_scan" and result["calibration_status"] == "REFERENCE_DETECTED"
    assert result["metric_status"] == "approximate"
    assert result["scale_factor"] == pytest.approx(1 / S, rel=0.05)


def test_moderate_disagreement_is_approximate(client, settings):
    # El usuario registró 1,15 m en vez de 1,00 m: la separación y el lado discrepan ~13 %.
    scan_id = make_scan(client, WIDE, separation=1.15)
    result = estimate(client, settings, scan_id)
    assert "SCALE_ESTIMATES_DISAGREE" in codes(result)
    assert result["calibration_status"] == "REFERENCE_DETECTED" and result["metric_status"] == "approximate"
    assert result["scale_factor"] is not None


def test_gross_disagreement_is_invalid_and_unscaled(client, settings):
    scan_id = make_scan(client, WIDE, separation=3.0)
    result = estimate(client, settings, scan_id)
    assert "SCALE_INCONSISTENT" in codes(result)
    assert result["calibration_status"] == "INVALID" and result["metric_status"] == "unscaled"
    assert result["scale_source"] == "unscaled" and result["scale_factor"] is None
    assert result["candidate_scale_factor"] is not None


def test_no_baseline_is_never_validated(client, settings):
    positions = [(0.0, 1.5, 0.0)] * 4
    scan_id = make_scan(client, positions)
    result = estimate(client, settings, scan_id, positions)
    assert result["metric_status"] != "validated"


def test_triangulation_drops_an_outlier_view():
    k = [1000.0, 1000.0, 640.0, 480.0]
    corners3d = np.array([[0.0, 0.1, 5.0], [0.1, 0.1, 5.0], [0.1, 0.0, 5.0], [0.0, 0.0, 5.0]])
    views = []
    for i, x in enumerate((-1.0, -0.5, 0.0, 0.5, 1.0)):
        t = np.array([-x, 0.0, 0.0])         # cámara en (x, 0, 0), sin rotación
        pixels = [[k[0] * (p[0] + t[0]) / p[2] + k[2], k[1] * p[1] / p[2] + k[3]] for p in corners3d]
        views.append({"frame_id": f"f{i}", "corners": pixels, "rotation": np.eye(3), "translation": t})
    views[2]["corners"] = [[u + 60, v] for u, v in views[2]["corners"]]
    tri = triangulate_marker(views, k, 3.0)
    assert tri is not None and tri["dropped_frame_ids"] == ["f2"]
    assert tri["side"] == pytest.approx(0.1, rel=0.01) and tri["reprojection_rms_px"] < 0.1
    assert triangulate_marker(views[:1], k, 3.0) is None


def run_stage(client, settings, scan_id, positions=WIDE):
    store = JobStore(settings.db_path)
    store.create_job(scan_id, {})
    job = store.claim_next_job()
    workspace = settings.scan_dir(scan_id) / "jobs" / job["job_id"] / "colmap"
    workspace.mkdir(parents=True)
    (workspace / "poses.json").write_text(json.dumps(poses_for(positions)))
    return store, scale_stage(JobContext(store, settings, job), workspace), workspace


def test_stage_persists_scale_per_scan(client, settings):
    scan_id = make_scan(client, WIDE)
    other = make_scan(client, WIDE)
    store, result, workspace = run_stage(client, settings, scan_id)
    assert result["metric_status"] == "validated"
    assert json.loads((workspace.parent / "scale.json").read_text())["scan_id"] == scan_id
    scan = client.get(f"/scans/{scan_id}").json()
    assert (scan["scale_source"], scan["calibration_status"], scan["metric_status"]) == \
        ("aruco_scan", "VALIDATED", "validated")
    assert store.get_scale_result(scan_id)["scale_factor"] == pytest.approx(result["scale_factor"])
    # La escala nunca pasa a otro escaneo.
    assert store.get_scale_result(other) is None
    assert client.get(f"/scans/{other}").json()["scale_source"] == "unscaled"


def test_stage_with_deferred_reference_is_unscaled(client, settings):
    scan_id = make_scan(client, WIDE, use_reference=False)
    client.put(f"/scans/{scan_id}/metric-reference", json={"decision": "defer_reference"})
    _, result, _ = run_stage(client, settings, scan_id)
    assert result["scale_factor"] is None and codes(result) == {"REFERENCE_DEFERRED"}
    scan = client.get(f"/scans/{scan_id}").json()
    assert (scan["scale_source"], scan["metric_status"]) == ("unscaled", "unscaled")


def test_stage_after_failed_precheck_is_never_validated(client, settings):
    # El usuario continuó tras una comprobación previa insuficiente: aunque la
    # escala sea consistente, queda aproximada y con un motivo explícito.
    scan_id = make_scan(client, WIDE)
    store = JobStore(settings.db_path)
    store.save_reference_check(scan_id, "scanit-v1", [], [], {"sufficient": False, "reasons": []}, C.UNCALIBRATED)
    _, result, _ = run_stage(client, settings, scan_id)
    assert "PRECHECK_INSUFFICIENT" in codes(result)
    assert (result["scale_source"], result["calibration_status"], result["metric_status"]) == \
        ("aruco_scan", "REFERENCE_DETECTED", "approximate")
    assert result["scale_factor"] == pytest.approx(1 / S, rel=0.03)
    scan = client.get(f"/scans/{scan_id}").json()
    assert scan["metric_status"] == "approximate"


def test_stage_after_sufficient_precheck_can_be_validated(client, settings):
    scan_id = make_scan(client, WIDE)
    client.post(f"/scans/{scan_id}/metric-reference/check")        # suficiente: REFERENCE_DETECTED
    _, result, _ = run_stage(client, settings, scan_id)
    assert result["metric_status"] == "validated" and "PRECHECK_INSUFFICIENT" not in codes(result)


def test_stage_without_poses_fails_explicitly(client, settings):
    from scanit.pipeline_error import PipelineError
    scan_id = make_scan(client, WIDE)
    store = JobStore(settings.db_path)
    store.create_job(scan_id, {})
    job = store.claim_next_job()
    with pytest.raises(PipelineError) as exc:
        scale_stage(JobContext(store, settings, job), settings.scan_dir(scan_id) / "jobs" / "x" / "colmap")
    assert exc.value.error_code == "POSES_NOT_FOUND"
