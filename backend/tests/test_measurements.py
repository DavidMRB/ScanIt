"""Mediciones, `m_real` y error (Task 010)."""

import copy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.geometry import process_geometry
from scanit.measurements import (MeasurementError, absolute_error, apply_references, build_measurements,
                                 measure_between, relative_error_percent)
from scanit.statuses import CalibrationStatus as C
from scanit.statuses import ScaleSource as S
from scanit.store import JobStore

from .test_geometry import RECT, scene

W, H, L = 4.0, 2.5, 5.0     # habitación rectangular alineada con los ejes, esquina en el origen


def room(unit="m"):
    corners = [(0, 0), (W, 0), (W, L), (0, L)]
    walls = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    floor = [[x, 0.0, z] for x, z in corners]
    result = {
        "schema_version": "1.0",
        "coordinate_system": {"name": "scanit-right-handed-y-up", "unit": unit, "origin": "reconstruction_origin",
                              "source_conversion": "arkit_colmap_opencv_open3d_to_scanit"},
        "surfaces": [{"id": "floor-1", "kind": "floor", "vertices": floor, "normal": [0, 1, 0]},
                     {"id": "ceiling-1", "kind": "ceiling", "vertices": [[x, H, z] for x, _, z in floor],
                      "normal": [0, -1, 0]}],
        "segments": [], "measurement_points": [],
        "bounds": {"min": [0, 0, 0], "max": [W, H, L]},
    }
    for i, ((x1, z1), (x2, z2)) in enumerate(walls, start=1):
        result["surfaces"].append({"id": f"wall-{i}", "kind": "wall", "normal": [0, 0, 1],
                                   "vertices": [[x1, 0, z1], [x2, 0, z2], [x2, H, z2], [x1, H, z1]]})
        result["segments"].append({"id": f"wall-{i}-base", "kind": "wall_base", "surface_ids": [f"wall-{i}"],
                                   "start": [x1, 0.0, z1], "end": [x2, 0.0, z2], "endpoints": "corners"})
    for i, (x, z) in enumerate(corners, start=1):
        # Cada esquina une la pared i-1 y la pared i (la anterior y la siguiente).
        adjacent = [f"wall-{(i - 2) % 4 + 1}", f"wall-{i}"]
        for name, y in (("floor", 0.0), ("ceiling", H)):
            result["measurement_points"].append({"id": f"corner-{i}-{name}", "kind": "corner",
                                                 "position": [x, y, z], "surface_ids": adjacent})
    return result


def by_id(measurements):
    return {m["measurement_id"]: m for m in measurements}


def test_validated_measurements_cover_walls_height_and_diagonals():
    m = by_id(build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED))
    assert [m[f"wall-{i}-length"]["value"] for i in (1, 2, 3, 4)] == pytest.approx([W, L, W, L])
    assert m["room-height"]["value"] == pytest.approx(H) and m["room-height"]["type"] == "height"
    diagonals = [x for x in m.values() if x["type"] == "diagonal"]
    assert len(diagonals) == 2 and all(d["value"] == pytest.approx((W ** 2 + L ** 2) ** 0.5) for d in diagonals)
    for x in m.values():
        assert (x["unit"], x["metric_status"], x["scale_source"], x["calibration_status"]) == \
            ("m", "validated", "aruco_scan", "VALIDATED")
        assert x["value_m"] == x["value"] and x["confidence"] == "high" and x["warnings"] == []
        assert x["source"] == "photogrammetry"


def test_approximate_measurements_are_kept_and_labelled():
    measurements = build_measurements(room(), S.ARUCO_SCAN, C.REFERENCE_DETECTED)
    assert len(measurements) == 7
    for x in measurements:
        assert x["unit"] == "m" and x["value_m"] == x["value"]
        assert x["metric_status"] == "approximate" and x["confidence"] == "medium"
        assert [w["code"] for w in x["warnings"]] == ["APPROXIMATE_SCALE"]
        assert "metric_status=approximate" in x["confidence_reasons"]


@pytest.mark.parametrize("calibration, code", [(C.UNCALIBRATED, "NO_METRIC_SCALE"), (C.INVALID, "REFERENCE_INVALID")])
def test_unscaled_measurements_keep_arbitrary_units_and_no_metres(calibration, code):
    measurements = build_measurements(room("arbitrary_unit"), S.UNSCALED, calibration)
    assert len(measurements) == 7
    for x in measurements:
        assert x["unit"] == "arbitrary_unit" and x["value_m"] is None and x["value"] > 0
        assert x["metric_status"] == "unscaled" and x["confidence"] == "low"
        assert [w["code"] for w in x["warnings"]] == [code]


def test_unit_must_agree_with_the_scale_state():
    with pytest.raises(MeasurementError) as exc:
        build_measurements(room("m"), S.UNSCALED, C.UNCALIBRATED)
    assert exc.value.error_code == "INCONSISTENT_UNIT_AND_SCALE"
    with pytest.raises(MeasurementError):
        build_measurements(room("arbitrary_unit"), S.ARUCO_SCAN, C.VALIDATED)


def test_wall_without_two_corners_has_low_confidence():
    spatial = room()
    spatial["segments"][0]["endpoints"] = "observed_extent"
    m = by_id(build_measurements(spatial, S.ARUCO_SCAN, C.VALIDATED))
    assert m["wall-1-length"]["confidence"] == "low" and m["wall-2-length"]["confidence"] == "high"
    assert any("observed_extent" in r for r in m["wall-1-length"]["confidence_reasons"])


def test_no_height_or_diagonals_without_the_needed_geometry():
    spatial = room()
    spatial["surfaces"] = [s for s in spatial["surfaces"] if s["kind"] != "ceiling"]
    spatial["measurement_points"] = spatial["measurement_points"][:6]    # 3 esquinas de suelo + techo
    m = build_measurements(spatial, S.ARUCO_SCAN, C.VALIDATED)
    assert {x["type"] for x in m} == {"length"}


# --- Error ---------------------------------------------------------------------

def test_error_formulas_match_the_spec_example():
    assert absolute_error(3.17, 3.20) == pytest.approx(0.03)
    assert relative_error_percent(3.17, 3.20) == pytest.approx(0.9375)
    assert relative_error_percent(3.30, 3.0) == pytest.approx(10.0)
    with pytest.raises(MeasurementError):
        relative_error_percent(1.0, 0)


def test_references_attach_by_id_and_the_latest_wins():
    base = build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED)
    refs = [{"reference_id": "ref-1", "measurement_id": "wall-1-length", "m_real": 3.9},
            {"reference_id": "ref-2", "measurement_id": "wall-1-length", "m_real": 4.1},
            {"reference_id": "ref-3", "measurement_id": "not-a-measurement", "m_real": 1.0}]
    m = by_id(apply_references(base, refs))
    w = m["wall-1-length"]
    assert (w["m_real"], w["reference_id"], w["error_status"]) == (4.1, "ref-2", "computed")
    assert w["absolute_error_m"] == pytest.approx(0.1) and w["relative_error_percent"] == pytest.approx(0.1 / 4.1 * 100)
    assert m["wall-2-length"]["error_status"] == "no_reference" and m["wall-2-length"]["m_real"] is None
    assert "m_real" not in base[0]            # no muta la entrada


def test_error_is_labelled_approximate_when_the_scale_is_approximate():
    base = build_measurements(room(), S.ARUCO_SCAN, C.REFERENCE_DETECTED)
    w = by_id(apply_references(base, [{"reference_id": "r", "measurement_id": "room-height", "m_real": 2.4}]))["room-height"]
    assert w["error_status"] == "computed" and w["metric_status"] == "approximate"
    assert w["absolute_error_m"] == pytest.approx(0.1)


def test_error_is_not_computed_without_metric_scale():
    base = build_measurements(room("arbitrary_unit"), S.UNSCALED, C.UNCALIBRATED)
    w = by_id(apply_references(base, [{"reference_id": "r", "measurement_id": "room-height", "m_real": 2.4}]))["room-height"]
    assert w["m_real"] == 2.4 and w["error_status"] == "not_computable_no_metric_scale"
    assert w["absolute_error_m"] is None and w["relative_error_percent"] is None


def test_measure_between_selected_points():
    spatial = room()
    m = measure_between(spatial, "corner-1-floor", "corner-3-ceiling", S.ARUCO_SCAN, C.VALIDATED)
    assert m["measurement_id"] == "distance-corner-1-floor-corner-3-ceiling" and m["type"] == "distance"
    assert m["value"] == pytest.approx((W ** 2 + L ** 2 + H ** 2) ** 0.5)
    with pytest.raises(MeasurementError) as exc:
        measure_between(spatial, "corner-1-floor", "nope", S.ARUCO_SCAN, C.VALIDATED)
    assert exc.value.error_code == "UNKNOWN_MEASUREMENT_POINT"
    with pytest.raises(MeasurementError):
        measure_between(spatial, "corner-1-floor", "corner-1-floor", S.ARUCO_SCAN, C.VALIDATED)


def test_measurements_from_real_geometry_output():
    colmap, colors, images, frames = scene(RECT)
    scale = 1 / 0.37
    geometry = process_geometry(colmap, colors, images, frames, scale, Settings())
    m = by_id(build_measurements(geometry.spatial_result, S.ARUCO_SCAN, C.VALIDATED))
    assert sorted(m[f"wall-{i}-length"]["value"] for i in (1, 2, 3, 4)) == pytest.approx([4, 4, 5, 5], rel=0.02)
    assert m["room-height"]["value"] == pytest.approx(2.5, abs=0.05)
    assert sorted(x["value"] for x in m.values() if x["type"] == "diagonal") == pytest.approx([41 ** 0.5] * 2, rel=0.02)


# --- API ------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(replace(Settings(), data_dir=tmp_path)), raise_server_exceptions=False)


def test_api_returns_measurements_with_error_and_accepts_reference_before_and_after(client, tmp_path):
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    # Se registra m_real antes de que exista la medición (spec 06).
    assert client.post(f"/scans/{scan_id}/measurement-references",
                       json={"measurement_id": "wall-1-length", "m_real": 3.9}).status_code == 201
    body = client.get(f"/scans/{scan_id}/measurements").json()
    assert body["measurements"] == [] and body["metric_status"] == "unscaled"

    store = JobStore(tmp_path / "scanit.sqlite3")
    store.save_scale_result(scan_id, "job-x", {}, S.ARUCO_SCAN, C.VALIDATED)
    store.replace_measurements(scan_id, build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED))
    body = client.get(f"/scans/{scan_id}/measurements").json()
    assert (body["scale_source"], body["calibration_status"], body["metric_status"]) == \
        ("aruco_scan", "VALIDATED", "validated")
    walls = by_id(body["measurements"])
    assert walls["wall-1-length"]["absolute_error_m"] == pytest.approx(0.1)
    assert walls["wall-1-length"]["relative_error_percent"] == pytest.approx(0.1 / 3.9 * 100)

    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "wall-1-length", "m_real": 4.0})
    walls = by_id(client.get(f"/scans/{scan_id}/measurements").json()["measurements"])
    assert walls["wall-1-length"]["absolute_error_m"] == pytest.approx(0.0, abs=1e-9)
    assert len(client.get(f"/scans/{scan_id}/measurements").json()["references"]) == 2

    # Reprocesar sustituye las mediciones pero conserva las referencias.
    store.replace_measurements(scan_id, copy.deepcopy(build_measurements(room(), S.ARUCO_SCAN, C.VALIDATED))[:2])
    after = client.get(f"/scans/{scan_id}/measurements").json()
    assert len(after["measurements"]) == 2 and len(after["references"]) == 2
