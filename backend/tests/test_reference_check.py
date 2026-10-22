"""Comprobación previa de la referencia ArUco con una escena sintética.

Dos marcadores DICT_4X4_50 (IDs 0 y 1, lado 0,10 m, separados 1,00 m) en un
plano a z = -3 m, vistos desde varias posiciones. Las poses siguen la
convención ARKit (cámara-a-mundo, mira a -z, y arriba)."""

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.store import JobStore

W, H = 1920, 1440
K = np.array([[1500.0, 0, 960], [0, 1500.0, 720], [0, 0, 1]])
SIDE = 0.10
WALL_Z = -3.0
CENTERS = {0: (-0.5, 1.5), 1: (0.5, 1.5)}


def render(camera_xyz, marker_ids):
    """JPEG con los marcadores proyectados por homografía."""
    canvas = np.full((H, W), 255, np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    t = np.array(camera_xyz, dtype=np.float64)
    for marker_id in marker_ids:
        marker = cv2.aruco.generateImageMarker(dictionary, marker_id, 200)
        padded = cv2.copyMakeBorder(marker, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
        cx, cy = CENTERS[marker_id]
        h = SIDE / 2 * 280 / 200
        world = [(cx - h, cy + h), (cx + h, cy + h), (cx + h, cy - h), (cx - h, cy - h)]
        dst = []
        for x, y in world:
            p = np.array([x, y, WALL_Z]) - t              # cámara ARKit
            cv_point = K @ np.array([p[0], -p[1], -p[2]])  # → OpenCV
            dst.append(cv_point[:2] / cv_point[2])
        src = np.array([[0, 0], [280, 0], [280, 280], [0, 280]], np.float32)
        homography = cv2.getPerspectiveTransform(src, np.array(dst, np.float32))
        warped = cv2.warpPerspective(padded, homography, (W, H), borderValue=255)
        canvas = np.minimum(canvas, warped)
    ok, data = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    return data.tobytes()


def metadata(frame_id, camera_xyz, timestamp):
    x, y, z = camera_xyz
    return {
        "frame_id": frame_id, "file": f"frames/{frame_id}.jpg", "timestamp": timestamp,
        "camera_transform": {"rows": 4, "columns": 4, "convention": "arkit-camera-to-world",
                             "values": [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z], [0, 0, 0, 1]]},
        "intrinsics": {"rows": 3, "columns": 3, "convention": "pixel", "values": K.tolist()},
        "image_width": W, "image_height": H, "tracking_state": "normal", "orientation": "landscape_right",
    }


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), raise_server_exceptions=False)


def make_scan(client, positions, marker_ids=(0, 1), separation=1.0, use_reference=True):
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    if use_reference:
        reference = {
            "decision": "use_reference",
            "board": {"board_id": "scanit-v1", "marker_type": "aruco", "dictionary": "DICT_4X4_50",
                      "marker_ids": [0, 1]},
            "known_dimensions": {"printed_marker_side_m": SIDE, "marker_separation_m": separation},
        }
        assert client.put(f"/scans/{scan_id}/metric-reference", json=reference).status_code == 200
    for i, position in enumerate(positions):
        fid = f"frame-{i:06d}"
        r = client.post(f"/scans/{scan_id}/frames", data={"metadata": json.dumps({"frames": [metadata(fid, position, i * 0.5)]})},
                        files=[("files", (f"{fid}.jpg", render(position, marker_ids), "image/jpeg"))])
        assert r.status_code == 200, r.text
    return scan_id


WIDE = [(-1.0, 1.4, 0.0), (-0.5, 1.5, 0.3), (0.0, 1.6, 0.0), (0.5, 1.5, 0.3), (1.0, 1.4, 0.0)]


def codes(body):
    return {r["code"] for r in body["reasons"]}


def test_sufficient_reference(client, settings):
    scan_id = make_scan(client, WIDE)
    r = client.post(f"/scans/{scan_id}/metric-reference/check")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sufficient"] is True and body["reasons"] == []
    assert body["calibration_status"] == "REFERENCE_DETECTED"
    assert body["scale_source"] == "unscaled" and body["metric_status"] == "unscaled"  # la escala es de 006c
    assert [m["frame_count"] for m in body["markers"]] == [5, 5]
    assert all(m["view_angle_spread_deg"] > 10 for m in body["markers"])
    assert body["scale_evidence"]["estimated_separation_m"] == pytest.approx(1.0, rel=0.05)
    assert client.get(f"/scans/{scan_id}").json()["calibration_status"] == "REFERENCE_DETECTED"

    observations = JobStore(settings.db_path).list_aruco_observations(scan_id)
    assert len(observations) == 10
    assert {o["frame_id"] for o in observations} == {f"frame-{i:06d}" for i in range(5)}
    # Repetir la comprobación no duplica observaciones.
    client.post(f"/scans/{scan_id}/metric-reference/check")
    assert len(JobStore(settings.db_path).list_aruco_observations(scan_id)) == 10


def test_second_marker_missing_is_insufficient_not_invented(client):
    scan_id = make_scan(client, WIDE, marker_ids=(0,))
    body = client.post(f"/scans/{scan_id}/metric-reference/check").json()
    assert body["sufficient"] is False
    assert "MARKER_NOT_DETECTED" in codes(body)
    assert body["calibration_status"] == "UNCALIBRATED"
    assert body["scale_evidence"]["estimated_separation_m"] is None


def test_too_few_frames(client):
    scan_id = make_scan(client, WIDE[:2])
    body = client.post(f"/scans/{scan_id}/metric-reference/check").json()
    assert body["sufficient"] is False and "MARKER_TOO_FEW_FRAMES" in codes(body)


def test_same_viewpoint_is_not_enough(client):
    scan_id = make_scan(client, [(0.0, 1.5, 0.0)] * 4)
    body = client.post(f"/scans/{scan_id}/metric-reference/check").json()
    assert body["sufficient"] is False and "INSUFFICIENT_VIEW_ANGLES" in codes(body)


def test_wrong_registered_separation_is_inconsistent(client):
    scan_id = make_scan(client, WIDE, separation=2.0)
    body = client.post(f"/scans/{scan_id}/metric-reference/check").json()
    assert body["sufficient"] is False and "INCONSISTENT_SEPARATION" in codes(body)
    assert body["scale_evidence"]["consistent"] is False


def test_unexpected_marker_ids_are_reported_not_used(client, settings):
    # IDs 0 y 1 son los esperados; el marcador 2 no pertenece a la board.
    CENTERS[2] = (0.0, 2.2)
    try:
        scan_id = make_scan(client, WIDE, marker_ids=(0, 1, 2))
        body = client.post(f"/scans/{scan_id}/metric-reference/check").json()
    finally:
        del CENTERS[2]
    assert body["sufficient"] is True
    assert body["ignored"]["unexpected_marker_ids"] == [2]


def test_subset_of_frames_and_unknown_ids(client):
    scan_id = make_scan(client, WIDE)
    ok = client.post(f"/scans/{scan_id}/metric-reference/check",
                     json={"frame_ids": ["frame-000000", "frame-000002", "frame-000004"]})
    assert ok.status_code == 200 and ok.json()["frames_checked"] == 3 and ok.json()["sufficient"] is True
    bad = client.post(f"/scans/{scan_id}/metric-reference/check", json={"frame_ids": ["nope"]})
    assert bad.status_code == 400 and bad.json()["error_code"] == "UNKNOWN_FRAME_IDS"


def test_preconditions(client):
    deferred = make_scan(client, [], use_reference=False)
    client.put(f"/scans/{deferred}/metric-reference", json={"decision": "defer_reference"})
    r = client.post(f"/scans/{deferred}/metric-reference/check")
    assert r.status_code == 409 and r.json()["error_code"] == "METRIC_REFERENCE_NOT_ENABLED"
    empty = make_scan(client, [])
    r = client.post(f"/scans/{empty}/metric-reference/check")
    assert r.status_code == 409 and r.json()["error_code"] == "NO_FRAMES_UPLOADED"
    assert client.post("/scans/nope/metric-reference/check").status_code == 404
