"""Genera los GLB y el result.json de prueba del visor con el exportador REAL del
backend (`scanit.export.write_glb`), para que los tests del visor lean exactamente
el formato que produce el pipeline.

    cd backend && source .venv/bin/activate && python ../web/tests/fixtures/make_fixtures.py
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from scanit.export import sha256_of, write_glb  # noqa: E402

OUT = Path(__file__).resolve().parent


def room_mesh():
    """Habitación de 4 x 2,5 x 5 m (suelo en y = 0) como 8 vértices y 12 triángulos."""
    x, y, z = 4.0, 2.5, 5.0
    vertices = np.array([[0, 0, 0], [x, 0, 0], [x, 0, z], [0, 0, z], [0, y, 0], [x, y, 0], [x, y, z], [0, y, z]],
                        dtype=np.float32)
    triangles = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                          [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], dtype=np.uint32)
    colors = np.linspace(0.2, 1.0, 8, dtype=np.float32)[:, None] * np.array([[1.0, 0.8, 0.6]], dtype=np.float32)
    normals = np.tile([0.0, 1.0, 0.0], (8, 1))
    return vertices, colors, normals, triangles


def main():
    extras = {"unit": "m", "scale_source": "aruco_scan", "metric_status": "validated", "scale_applied": True}
    v, c, n, t = room_mesh()
    write_glb(OUT / "room-mesh.glb", v, c, n, t, extras)

    rng = np.random.default_rng(3)
    points = rng.uniform([0, 0, 0], [4, 2.5, 5], (2000, 3)).astype(np.float32)
    write_glb(OUT / "room-points.glb", points, rng.uniform(0, 1, (2000, 3)).astype(np.float32), None, None,
              dict(extras, unit="arbitrary_unit", scale_source="unscaled", metric_status="unscaled", scale_applied=False))

    (OUT / "result-validated.json").write_text(json.dumps({
        "schema_version": "1.0", "scan_id": "scan-fixture", "capture_method": "photogrammetry",
        "scale_source": "aruco_scan", "calibration_status": "VALIDATED", "processing_status": "COMPLETED",
        "publication_status": "PUBLISHED", "metric_status": "validated", "warnings": [],
        "provenance": {"reconstruction": "colmap_sfm", "cloud_source": "sparse"},
        "spatial_result": {"coordinate_system": {"name": "scanit-right-handed-y-up", "unit": "m"}},
        "model": {"format": "glb", "storage_key": "scans/scan-fixture/model.glb"}}, indent=2))
    (OUT / "result-unscaled.json").write_text(json.dumps({
        "schema_version": "1.0", "scan_id": "scan-fixture", "capture_method": "photogrammetry",
        "scale_source": "unscaled", "calibration_status": "UNCALIBRATED", "processing_status": "COMPLETED",
        "publication_status": "PUBLISHED", "metric_status": "unscaled",
        "warnings": [{"code": "REFERENCE_DEFERRED", "message": "El usuario eligió 'Hacerlo después'.", "source": "scale"}],
        "provenance": {"reconstruction": "colmap_sfm", "cloud_source": "sparse"},
        "spatial_result": {"coordinate_system": {"name": "scanit-right-handed-y-up", "unit": "arbitrary_unit"}},
        "model": {"format": "glb", "storage_key": "scans/scan-fixture/model.glb"}}, indent=2))
    manifest = {name: sha256_of(OUT / name) for name in ("room-mesh.glb", "room-points.glb")}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print("fixtures generadas:", manifest)


if __name__ == "__main__":
    main()
