"""Genera los GLB y los result.json de prueba del visor con el código REAL del backend
(`scanit.export.write_glb`, `scanit.measurements`), para que los tests del visor lean
exactamente el formato que produce el pipeline: `spatial_result` con superficies, esquinas
y segmentos, y `measurements` con `m_real` y error ya aplicados.

    cd backend && source .venv/bin/activate && python ../web/tests/fixtures/make_fixtures.py
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from scanit.export import GlbLayer, sha256_of, structure_layer, write_glb, write_glb_layers  # noqa: E402
from scanit.measurements import apply_references, build_measurements  # noqa: E402
from scanit.statuses import CalibrationStatus as C  # noqa: E402
from scanit.statuses import ScaleSource as S  # noqa: E402

OUT = Path(__file__).resolve().parent
W, H, L = 4.0, 2.5, 5.0     # habitación rectangular alineada con los ejes, esquina en el origen


def room_mesh():
    """Habitación de 4 x 2,5 x 5 m (suelo en y = 0) como 8 vértices y 12 triángulos."""
    vertices = np.array([[0, 0, 0], [W, 0, 0], [W, 0, L], [0, 0, L], [0, H, 0], [W, H, 0], [W, H, L], [0, H, L]],
                        dtype=np.float32)
    triangles = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                          [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], dtype=np.uint32)
    colors = np.linspace(0.2, 1.0, 8, dtype=np.float32)[:, None] * np.array([[1.0, 0.8, 0.6]], dtype=np.float32)
    normals = np.tile([0.0, 1.0, 0.0], (8, 1))
    return vertices, colors, normals, triangles


def spatial_result(unit):
    """`spatial_result` (docs/contracts/spatial-result.md) de la habitación, con esquinas y segmentos."""
    corners = [(0, 0), (W, 0), (W, L), (0, L)]
    floor = [[x, 0.0, z] for x, z in corners]
    result = {
        "schema_version": "1.0",
        "coordinate_system": {"name": "scanit-right-handed-y-up", "unit": unit, "origin": "reconstruction_origin",
                              "source_conversion": "arkit_colmap_opencv_open3d_to_scanit"},
        "surfaces": [{"id": "floor-1", "kind": "floor", "vertices": floor[::-1], "normal": [0, 1, 0]},
                     {"id": "ceiling-1", "kind": "ceiling", "vertices": [[x, H, z] for x, _, z in floor],
                      "normal": [0, -1, 0]}],
        "segments": [], "measurement_points": [],
        "bounds": {"min": [0, 0, 0], "max": [W, H, L]},
    }
    for i, ((x1, z1), (x2, z2)) in enumerate(zip(corners, corners[1:] + corners[:1]), start=1):
        result["surfaces"].append({"id": f"wall-{i}", "kind": "wall", "normal": [0, 0, 1],
                                   "vertices": [[x1, 0, z1], [x2, 0, z2], [x2, H, z2], [x1, H, z1]]})
        result["segments"].append({"id": f"wall-{i}-base", "kind": "wall_base", "surface_ids": [f"wall-{i}"],
                                   "start": [x1, 0.0, z1], "end": [x2, 0.0, z2], "endpoints": "corners"})
    for i, (x, z) in enumerate(corners, start=1):
        adjacent = [f"wall-{(i - 2) % 4 + 1}", f"wall-{i}"]
        for name, y in (("floor", 0.0), ("ceiling", H)):
            result["measurement_points"].append({"id": f"corner-{i}-{name}", "kind": "corner",
                                                 "position": [x, y, z], "surface_ids": adjacent})
    return result


def result_json(*, unit, scale_source, calibration, metric, references, warnings, reconstruction="colmap_sfm"):
    spatial = spatial_result(unit)
    measurements = apply_references(build_measurements(spatial, scale_source, calibration), references)
    return {
        "schema_version": "1.0", "scan_id": "scan-fixture", "capture_method": "photogrammetry",
        "scale_source": scale_source.value, "calibration_status": calibration.value, "processing_status": "COMPLETED",
        "publication_status": "PUBLISHED", "metric_status": metric, "warnings": warnings,
        "provenance": {"reconstruction": reconstruction, "cloud_source": "sparse"},
        "spatial_result": spatial, "measurements": measurements,
        "model": {"format": "glb", "storage_key": "scans/scan-fixture/model.glb"},
    }


def main():
    extras = {"unit": "m", "scale_source": "aruco_scan", "metric_status": "validated", "scale_applied": True}
    v, c, n, t = room_mesh()
    write_glb(OUT / "room-mesh.glb", v, c, n, t, extras)

    rng = np.random.default_rng(3)
    points = rng.uniform([0, 0, 0], [W, H, L], (2000, 3)).astype(np.float32)
    write_glb(OUT / "room-points.glb", points, rng.uniform(0, 1, (2000, 3)).astype(np.float32), None, None,
              dict(extras, unit="arbitrary_unit", scale_source="unscaled", metric_status="unscaled", scale_applied=False))

    # Dos capas (modo "both"): estructura cerrada + detalle. Genera el visor su interruptor Estructura/Detalle.
    spatial = spatial_result("m")
    detail = GlbLayer("detail", v, c, n, t)
    write_glb_layers(OUT / "room-layers.glb", [structure_layer(spatial), detail],
                     dict(extras, model_mode="both", layers=["structure", "detail"], default_layer="structure"))

    references = [
        {"reference_id": "ref-1", "measurement_id": "wall-1-length", "m_real": 4.05},
        {"reference_id": "ref-2", "measurement_id": "room-height", "m_real": 2.4},
    ]
    outputs = {
        "result-validated.json": result_json(unit="m", scale_source=S.ARUCO_SCAN, calibration=C.VALIDATED,
                                             metric="validated", references=references, warnings=[]),
        "result-approximate.json": result_json(
            unit="m", scale_source=S.ARUCO_SCAN, calibration=C.REFERENCE_DETECTED, metric="approximate",
            references=references,
            warnings=[{"code": "MARKER_TOO_FEW_FRAMES", "message": "Pocos frames con el marcador.", "source": "scale"}]),
        "result-unscaled.json": result_json(
            unit="arbitrary_unit", scale_source=S.UNSCALED, calibration=C.UNCALIBRATED, metric="unscaled",
            references=references,
            warnings=[{"code": "REFERENCE_DEFERRED", "message": "El usuario eligió 'Hacerlo después'.", "source": "scale"}]),
    }
    for name, body in outputs.items():
        (OUT / name).write_text(json.dumps(body, indent=2))
    manifest = {name: sha256_of(OUT / name) for name in ("room-mesh.glb", "room-points.glb", "room-layers.glb")}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print("fixtures generadas:", sorted(outputs), manifest)


if __name__ == "__main__":
    main()
