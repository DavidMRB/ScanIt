"""GLB y `result.json` (Task 011)."""

import json
from dataclasses import replace

import numpy as np
import open3d as o3d
import pytest
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.export import (assemble_result, conversion_artifacts, export_glb, glb_extras, model_info,
                           read_glb_document, sha256_of, structure_layer, write_glb)
from scanit.measurements import build_measurements
from scanit.pipeline_error import PipelineError
from scanit.statuses import CalibrationStatus as C
from scanit.statuses import ScaleSource as S
from scanit.store import JobStore

from .test_geometry import rect_result, settings  # noqa: F401  (fixtures)

COMPONENT_SIZE = {5126: 4, 5125: 4}
TYPE_COUNT = {"SCALAR": 1, "VEC3": 3}


def accessor_array(document, binary, index):
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    dtype = {5126: "<f4", 5125: "<u4"}[accessor["componentType"]]
    n = accessor["count"] * TYPE_COUNT[accessor["type"]]
    data = np.frombuffer(binary, dtype=dtype, count=n, offset=view["byteOffset"])
    return data.reshape(-1, TYPE_COUNT[accessor["type"]]) if accessor["type"] != "SCALAR" else data


TRI_POSITIONS = np.array([[0, 0, 0], [2, 0, 0], [2, 3, 0], [0, 3, 0]], dtype=np.float32)
TRI_INDICES = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
COLORS = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]], dtype=np.float32)


def test_glb_structure_round_trips(tmp_path):
    path = tmp_path / "m.glb"
    normals = np.tile([0.0, 0.0, 1.0], (4, 1))
    summary = write_glb(path, TRI_POSITIONS, COLORS, normals, TRI_INDICES, {"unit": "m", "scale_source": "aruco_scan"})
    document, binary = read_glb_document(path)
    assert summary == {"vertex_count": 4, "triangle_count": 2, "primitive": "triangles", "has_colors": True,
                       "has_normals": True, "bounds": {"min": [0.0, 0.0, 0.0], "max": [2.0, 3.0, 0.0]}}
    assert len(path.read_bytes()) % 4 == 0 and document["asset"]["version"] == "2.0"
    primitive = document["meshes"][0]["primitives"][0]
    assert primitive["mode"] == 4 and set(primitive["attributes"]) == {"POSITION", "NORMAL", "COLOR_0"}
    assert np.array_equal(accessor_array(document, binary, primitive["attributes"]["POSITION"]), TRI_POSITIONS)
    assert np.array_equal(accessor_array(document, binary, primitive["attributes"]["COLOR_0"]), COLORS)
    assert np.array_equal(accessor_array(document, binary, primitive["indices"]).reshape(-1, 3), TRI_INDICES)
    pos = document["accessors"][primitive["attributes"]["POSITION"]]
    assert pos["min"] == [0, 0, 0] and pos["max"] == [2, 3, 0]
    assert document["buffers"][0]["byteLength"] == len(binary)
    assert document["asset"]["extras"] == {"unit": "m", "scale_source": "aruco_scan"}
    assert document["materials"][0]["extensions"] == {"KHR_materials_unlit": {}}


def test_open3d_can_load_the_glb(tmp_path):
    path = tmp_path / "m.glb"
    write_glb(path, TRI_POSITIONS, COLORS, None, TRI_INDICES, {})
    mesh = o3d.io.read_triangle_mesh(str(path))
    assert len(mesh.vertices) == 4 and len(mesh.triangles) == 2


def test_point_cloud_fallback_and_invalid_geometry(tmp_path):
    path = tmp_path / "p.glb"
    summary = write_glb(path, TRI_POSITIONS, COLORS, None, None, {})
    document, _ = read_glb_document(path)
    assert summary["primitive"] == "points" and document["meshes"][0]["primitives"][0]["mode"] == 0
    assert "indices" not in document["meshes"][0]["primitives"][0]
    for positions, triangles in ((np.zeros((0, 3)), None), (np.array([[0, 0, np.nan]]), None),
                                 (TRI_POSITIONS, np.array([[0, 1, 9]]))):
        with pytest.raises(PipelineError) as exc:
            write_glb(tmp_path / "bad.glb", positions, None, None, triangles, {})
        assert exc.value.error_code == "GLB_INVALID_GEOMETRY"


def test_export_of_real_geometry_preserves_scale_and_orientation(rect_result, tmp_path):  # noqa: F811
    extras = glb_extras("scan-x", "job-x", "m", {"scale_source": "aruco_scan", "calibration_status": "VALIDATED",
                                                 "metric_status": "validated"}, "sparse", rect_result.transform)
    path = tmp_path / "room.glb"
    summary = export_glb(path, rect_result, extras)
    document, binary = read_glb_document(path)
    positions = accessor_array(document, binary, document["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    # Mismo sistema y unidades que la geometría (identidad scanit → glTF): suelo en y ≈ 0, techo en y ≈ 2,5 m.
    assert summary["primitive"] == "triangles" and summary["triangle_count"] > 100
    assert positions[:, 1].min() == pytest.approx(0, abs=0.1) and positions[:, 1].max() == pytest.approx(2.5, abs=0.2)
    meta = document["asset"]["extras"]
    assert (meta["unit"], meta["scale_source"], meta["metric_status"]) == ("m", "aruco_scan", "validated")
    assert meta["coordinate_system"]["gltf_conversion"] == "identity" and meta["coordinate_system"]["up_axis"] == "+y"
    assert meta["scale_applied"] is True and meta["scale_factor"] == pytest.approx(1 / 0.37)


# --- Capas: estructura y detalle --------------------------------------------------

def _extras(rect_result, mode):  # noqa: F811
    return glb_extras("scan-x", "job-x", "m", {"scale_source": "aruco_scan", "calibration_status": "VALIDATED",
                                               "metric_status": "validated"}, "sparse", rect_result.transform, mode)


def _node_primitive(document, binary, name):
    node = next(n for n in document["nodes"] if n["name"] == name)
    primitive = document["meshes"][node["mesh"]]["primitives"][0]
    positions = accessor_array(document, binary, primitive["attributes"]["POSITION"])
    triangles = accessor_array(document, binary, primitive["indices"]).reshape(-1, 3)
    return primitive, positions, triangles


def test_structure_layer_is_a_closed_room_seen_from_the_inside(rect_result):  # noqa: F811
    layer = structure_layer(rect_result.spatial_result)
    assert layer.name == "structure" and layer.double_sided is False
    surfaces = rect_result.spatial_result["surfaces"]
    # Un cuarto cerrado: 4 paredes (2 triángulos) + suelo y techo (2 triángulos cada uno, un cuadrilátero).
    assert len(layer.triangles) == 4 * 2 + 2 + 2
    # Cada triángulo gira en el sentido de la normal de su superficie (la cara frontal mira al interior).
    triangle_normals = []
    for a, b, c in layer.triangles:
        n = np.cross(layer.positions[b] - layer.positions[a], layer.positions[c] - layer.positions[a])
        triangle_normals.append(n / np.linalg.norm(n))
    declared = layer.normals[layer.triangles[:, 0]]
    assert np.all(np.einsum("ij,ij->i", np.array(triangle_normals), declared) > 0.99)
    # Y esa normal apunta hacia el centro de la habitación.
    centre = np.mean([v for s in surfaces for v in s["vertices"]], axis=0)
    for tri, normal in zip(layer.triangles, declared):
        assert np.dot(normal, centre - layer.positions[tri[0]]) > 0


def test_structure_layer_triangulates_a_concave_floor():
    l_floor = [[0, 0, 0], [4, 0, 0], [4, 0, 2], [2, 0, 2], [2, 0, 5], [0, 0, 5]]
    spatial = {"surfaces": [
        {"id": "floor-1", "kind": "floor", "vertices": l_floor[::-1], "normal": [0, 1, 0]},
        {"id": "ceiling-1", "kind": "ceiling", "vertices": [[x, 2.5, z] for x, _, z in l_floor], "normal": [0, -1, 0]}]}
    layer = structure_layer(spatial)
    areas = []
    for a, b, c in layer.triangles[:4]:                         # suelo: 6 vértices → 4 triángulos
        n = np.cross(layer.positions[b] - layer.positions[a], layer.positions[c] - layer.positions[a])
        assert n[1] > 0                                          # mira hacia +y
        areas.append(0.5 * np.linalg.norm(n))
    assert sum(areas) == pytest.approx(14)                       # área de la L, sin cubrir la muesca


def test_structure_layer_needs_surfaces():
    with pytest.raises(PipelineError) as exc:
        structure_layer({"surfaces": []})
    assert exc.value.error_code == "STRUCTURE_NOT_AVAILABLE"


@pytest.mark.parametrize("mode,names", [("structure", ["structure"]), ("detail", ["detail"]),
                                        ("both", ["structure", "detail"])])
def test_export_modes_write_one_node_per_layer(rect_result, tmp_path, mode, names):  # noqa: F811
    path = tmp_path / f"{mode}.glb"
    summary = export_glb(path, rect_result, _extras(rect_result, mode), mode)
    document, binary = read_glb_document(path)
    assert [n["name"] for n in document["nodes"]] == names
    assert document["scenes"][0]["nodes"] == list(range(len(names)))
    assert [layer["name"] for layer in summary["layers"]] == names and summary["mode"] == mode
    extras = document["asset"]["extras"]
    assert (extras["model_mode"], extras["layers"], extras["default_layer"]) == (mode, names, names[0])
    for name in names:
        primitive, positions, triangles = _node_primitive(document, binary, name)
        assert primitive["mode"] == 4 and len(triangles) > 0
        # Todas las capas comparten sistema y unidades: suelo en y ≈ 0, techo en y ≈ 2,5.
        assert positions[:, 1].min() == pytest.approx(0, abs=0.1) and positions[:, 1].max() == pytest.approx(2.5, abs=0.2)
    if "structure" in names:
        structure = next(n for n in document["nodes"] if n["name"] == "structure")
        index = document["meshes"][structure["mesh"]]["primitives"][0]["material"]
        assert document["materials"][index]["doubleSided"] is False
    if "detail" in names:
        detail = next(n for n in document["nodes"] if n["name"] == "detail")
        assert document["materials"][document["meshes"][detail["mesh"]]["primitives"][0]["material"]]["doubleSided"]


def test_detail_mode_keeps_the_single_double_sided_material(rect_result, tmp_path):  # noqa: F811
    path = tmp_path / "detail.glb"
    export_glb(path, rect_result, _extras(rect_result, "detail"), "detail")
    document, _ = read_glb_document(path)
    assert len(document["materials"]) == 1 and document["materials"][0]["doubleSided"] is True


def test_unknown_mode_is_an_explicit_error(rect_result, tmp_path):  # noqa: F811
    with pytest.raises(PipelineError) as exc:
        export_glb(tmp_path / "x.glb", rect_result, {}, "todo")
    assert exc.value.error_code == "INVALID_MODEL_MODE"


def test_model_info_reports_mode_and_layers(tmp_path):
    glb = tmp_path / "m.glb"
    glb.write_bytes(b"glTF")
    assert "mode" not in model_info("scan-x", glb)                      # resultados anteriores: sin cambios
    assert model_info("scan-x", glb, "both")["layers"] == ["structure", "detail"]
    assert model_info("scan-x", glb, "structure")["mode"] == "structure"


# --- result.json -----------------------------------------------------------------

@pytest.fixture
def stored(rect_result, tmp_path):  # noqa: F811
    settings = replace(Settings(), data_dir=tmp_path)
    client = TestClient(create_app(settings))
    scan_id = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    store = JobStore(settings.db_path)
    job_dir = settings.scan_dir(scan_id) / "jobs" / "job-1"
    (job_dir / "geometry").mkdir(parents=True)
    (job_dir / "colmap").mkdir()
    (job_dir / "geometry" / "geometry.json").write_text(json.dumps(rect_result.summary()))
    (job_dir / "colmap" / "colmap_result.json").write_text(json.dumps({
        "sfm": {"registered_count": 24, "unregistered_frame_ids": ["f1"], "num_points3d": 2800,
                "mean_reprojection_error_px": 0.23},
        "mvs": {"status": "skipped"}}))
    scale = {"scale_source": "aruco_scan", "calibration_status": "REFERENCE_DETECTED", "metric_status": "approximate",
             "scale_factor": 2.7, "board_id": "scanit-v1", "separation": {"known_separation_m": 1.0},
             "reasons": [{"code": "MARKER_TOO_FEW_FRAMES", "message": "pocos", "marker_id": 0}]}
    store.save_scale_result(scan_id, "job-1", scale, S.ARUCO_SCAN, C.REFERENCE_DETECTED)
    store.replace_measurements(scan_id, build_measurements(rect_result.spatial_result, S.ARUCO_SCAN,
                                                           C.REFERENCE_DETECTED))
    return settings, client, store, scan_id


def test_result_json_follows_the_contract(stored):
    settings, client, store, scan_id = stored
    model = {"format": "glb", "storage_key": f"scans/{scan_id}/model.glb"}
    result = assemble_result(store, settings, scan_id, "job-1", model)
    json.dumps(result)
    # docs/contracts/storage-and-result.md
    for key in ("schema_version", "scan_id", "capture_method", "scale_source", "calibration_status",
                "processing_status", "publication_status", "warnings", "metric_status", "spatial_result",
                "measurements", "model"):
        assert key in result
    assert (result["scale_source"], result["calibration_status"], result["metric_status"]) == \
        ("aruco_scan", "REFERENCE_DETECTED", "approximate")
    assert result["capture_method"] == "photogrammetry" and result["processing_status"] == "COMPLETED"
    assert result["publication_status"] == "NOT_PUBLISHED" and result["model"] == model
    assert result["spatial_result"]["coordinate_system"]["unit"] == "m"
    assert [w["code"] for w in result["warnings"] if w["source"] == "scale"] == ["MARKER_TOO_FEW_FRAMES"]
    assert result["provenance"]["registered_images"] == 24 and result["provenance"]["reconstruction"] == "colmap_sfm"
    assert result["scale"]["scale_factor"] == 2.7
    # Las mediciones aproximadas se conservan, etiquetadas.
    assert result["measurements"] and all(m["metric_status"] == "approximate" and m["unit"] == "m"
                                          for m in result["measurements"])


def test_result_json_can_be_regenerated_with_m_real(stored):
    settings, client, store, scan_id = stored
    model = {"format": "glb", "storage_key": f"scans/{scan_id}/model.glb"}
    first = assemble_result(store, settings, scan_id, "job-1", model)
    assert all(m["error_status"] == "no_reference" for m in first["measurements"])
    client.post(f"/scans/{scan_id}/measurement-references", json={"measurement_id": "room-height", "m_real": 2.4})
    second = assemble_result(store, settings, scan_id, "job-1", model)
    height = next(m for m in second["measurements"] if m["measurement_id"] == "room-height")
    assert height["error_status"] == "computed" and height["absolute_error_m"] == pytest.approx(
        abs(height["value_m"] - 2.4))
    assert height["metric_status"] == "approximate"


def test_unscaled_result_keeps_arbitrary_unit(stored, rect_result):  # noqa: F811
    settings, client, store, scan_id = stored
    store.save_scale_result(scan_id, "job-1", {"scale_source": "unscaled", "calibration_status": "UNCALIBRATED",
                                               "metric_status": "unscaled", "scale_factor": None, "reasons": []},
                            S.UNSCALED, C.UNCALIBRATED)
    result = assemble_result(store, settings, scan_id, "job-1", {"format": "glb", "storage_key": "p"})
    assert (result["scale_source"], result["metric_status"]) == ("unscaled", "unscaled")
    assert result["scale"]["scale_factor"] is None


def test_missing_inputs_fail_explicitly(stored, tmp_path):
    settings, client, store, scan_id = stored
    other = client.post("/scans", json={"device_model": "iPhone14,7", "ios_version": "17.5"}).json()["scan_id"]
    with pytest.raises(PipelineError) as exc:
        assemble_result(store, settings, other, "job-1", {})
    assert exc.value.error_code == "RESULT_INPUTS_MISSING"


def test_artifact_entries(tmp_path):
    scan_dir = tmp_path / "scan"
    output = scan_dir / "jobs" / "job-1" / "output"
    output.mkdir(parents=True)
    (output / "model.glb").write_bytes(b"glb")
    (output / "result.json").write_text("{}")
    artifacts = conversion_artifacts("scan-x", "job-1", output, scan_dir)
    assert [a["name"] for a in artifacts] == ["model.glb", "result.json"]
    assert artifacts[0]["storage_key"] == "scans/scan-x/model.glb" and artifacts[0]["kind"] == "model"
    assert artifacts[0]["content_type"] == "model/gltf-binary" and artifacts[0]["size_bytes"] == 3
    assert artifacts[0]["sha256"] == sha256_of(output / "model.glb")
    assert artifacts[1]["local_path"].replace("\\", "/") == "jobs/job-1/output/result.json"
