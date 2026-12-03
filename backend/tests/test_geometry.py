"""Geometría con Open3D (Task 009) sobre habitaciones sintéticas.

La habitación se define en el mundo ARKit (y arriba) con un giro y un
desplazamiento arbitrarios, y se pasa al "mundo COLMAP" con una similitud
desconocida (escala `S`, rotación con inclinación, traslación). Las poses de
cámara son coherentes con ambos mundos, como las de un SfM real."""

import json
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest

from scanit.config import Settings
from scanit import geometry
from scanit.geometry import process_geometry
from scanit.pipeline_error import PipelineError

from . import synthetic_room as room
from .test_scale import D, rotation_to_quaternion

S = 0.37
HEIGHT = 2.5


def rot(axis, degrees):
    a = np.radians(degrees)
    c, s = np.cos(a), np.sin(a)
    return {"x": np.array([[1, 0, 0], [0, c, -s], [0, s, c]]),
            "y": np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])}[axis]


RW = rot("x", 20) @ rot("y", 40)         # mundo ARKit → mundo COLMAP (inclinación arbitraria)
TW = np.array([1.5, -0.8, 3.0])
ROOM_YAW = rot("y", 25)                   # la habitación no está alineada con los ejes de ARKit
ROOM_SHIFT = np.array([-1.0, 0.0, 2.0])
RECT = [(0, 0), (4, 0), (4, 5), (0, 5)]
L_SHAPE = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 5), (0, 5)]


def polygon_area(polygon):
    return 0.5 * abs(sum(x1 * z2 - x2 * z1 for (x1, z1), (x2, z2) in zip(polygon, polygon[1:] + polygon[:1])))


def polygon_centroid(polygon):
    """Centroide del área (cae dentro de una L; la media de los vértices puede caer sobre una pared)."""
    ring = list(zip(polygon, polygon[1:] + polygon[:1]))
    area = sum(x1 * z2 - x2 * z1 for (x1, z1), (x2, z2) in ring)
    cx = sum((x1 + x2) * (x1 * z2 - x2 * z1) for (x1, z1), (x2, z2) in ring) / (3 * area)
    cz = sum((z1 + z2) * (x1 * z2 - x2 * z1) for (x1, z1), (x2, z2) in ring) / (3 * area)
    return cx, cz


def inside(polygon, x, z):
    ok = False
    for (x1, z1), (x2, z2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (z1 > z) != (z2 > z) and x < (x2 - x1) * (z - z1) / (z2 - z1) + x1:
            ok = not ok
    return ok


def sample_polygon_room(polygon, density=450, noise=0.004, seed=1):
    """Suelo, techo y paredes de un polígono (x, z), con ruido y valores atípicos."""
    rng = np.random.default_rng(seed)
    pts = []
    lo, hi = np.min(polygon, axis=0), np.max(polygon, axis=0)
    for y in (0.0, HEIGHT):
        n = 0
        while n < int(density * polygon_area(polygon)):
            p = rng.uniform(lo, hi)
            if inside(polygon, *p):
                pts.append([p[0], y, p[1]])
                n += 1
    for (x1, z1), (x2, z2) in zip(polygon, polygon[1:] + polygon[:1]):
        length = np.hypot(x2 - x1, z2 - z1)
        for _ in range(int(density * length * HEIGHT)):
            t, y = rng.uniform(0, 1), rng.uniform(0, HEIGHT)
            pts.append([x1 + t * (x2 - x1), y, z1 + t * (z2 - z1)])
    pts = np.array(pts) + rng.normal(0, noise, (len(pts), 3))
    outliers = rng.uniform(lo.min() - 1, hi.max() + 1, (60, 3)) * [1, 0.6, 1]
    return np.vstack([pts, outliers])


def scene(polygon, keep=None, **kw):
    """Nube COLMAP, colores, imágenes (poses COLMAP) y frames (poses ARKit). `keep(puntos)` filtra la
    habitación en su propio sistema (para simular lo que no se escaneó)."""
    room_points = sample_polygon_room(polygon, **kw)
    if keep is not None:
        room_points = room_points[keep(room_points)]
    ark = room_points @ ROOM_YAW.T + ROOM_SHIFT
    colmap = S * ark @ RW.T + TW
    colors = np.full((len(ark), 3), 0.6)
    mean_x, mean_z = polygon_centroid(polygon)
    center = np.array([mean_x, 1.3, mean_z]) @ ROOM_YAW.T + ROOM_SHIFT
    images, frames = [], []
    for i in range(16):
        angle = 2 * np.pi * i / 16
        m_rot = room.camera_to_world_rotation(angle + np.pi, np.radians(8) * (1 if i % 2 else -1))
        position = center + np.array([0.6 * np.sin(angle), 0.0, 0.6 * np.cos(angle)])
        r_w2c = (RW @ m_rot @ D).T
        c_colmap = S * RW @ position + TW
        images.append({"frame_id": f"frame-{i:06d}", "qvec_wxyz": rotation_to_quaternion(r_w2c),
                       "tvec": (-r_w2c @ c_colmap).tolist()})
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = m_rot, position
        frames.append({"frame_id": f"frame-{i:06d}", "camera_transform": {"values": m.tolist()}})
    return colmap, colors, images, frames


@pytest.fixture(scope="module")
def settings():
    return Settings()


@pytest.fixture(scope="module")
def rect_result(settings):
    colmap, colors, images, frames = scene(RECT)
    return process_geometry(colmap, colors, images, frames, 1 / S, settings)


def by_kind(result, kind):
    return [s for s in result.spatial_result["surfaces"] if s["kind"] == kind]


def test_rectangular_room_is_oriented_scaled_and_decomposed(rect_result):
    r = rect_result
    assert [len(by_kind(r, k)) for k in ("floor", "ceiling", "wall")] == [1, 1, 4]
    assert r.warnings == []
    assert r.dimensions["room_height"] == pytest.approx(HEIGHT, abs=0.05)
    lengths = sorted(w["length"] for w in r.dimensions["wall_lengths"])
    assert lengths == pytest.approx([4, 4, 5, 5], rel=0.02)
    assert all(w["endpoints"] == "corners" for w in r.dimensions["wall_lengths"])
    assert r.quality["corner_count"] == 4 and len(r.spatial_result["measurement_points"]) == 8
    # Suelo en y = 0 y origen en el mínimo de x y z; el eje vertical es y.
    bounds = r.spatial_result["bounds"]
    assert bounds["min"][1] == pytest.approx(0, abs=0.03)
    assert bounds["max"][1] == pytest.approx(HEIGHT, abs=0.05)
    assert bounds["min"][0] == pytest.approx(0, abs=1e-6) and bounds["min"][2] == pytest.approx(0, abs=1e-6)
    assert r.spatial_result["coordinate_system"]["unit"] == "m"
    assert r.transform["scale_applied"] is True and r.quality["gravity_spread"]["max_deg"] < 0.5
    # La habitación está girada 25° respecto a los ejes: dos grupos de paredes perpendiculares.
    assert len(r.dimensions["wall_groups"]) == 2


def test_room_heading_keeps_lengths_and_rotates_the_cloud_with_the_surfaces(settings, monkeypatch):
    points, colors, images, frames = scene(RECT, density=120)
    detected = []
    detect = geometry.detect_planes

    def same_planes(cloud, diagonal, config):
        if not detected:
            detected.extend(detect(cloud, diagonal, config))
        return deepcopy(detected)

    monkeypatch.setattr(geometry, "detect_planes", same_planes)
    original = process_geometry(points, colors, images, frames, 1 / S, settings, build_mesh=False)
    aligned = process_geometry(points, colors, images, frames, 1 / S, settings, build_mesh=False, room_shape="irregular")
    assert aligned.dimensions["wall_lengths"] == original.dimensions["wall_lengths"]
    reference = aligned.spatial_result["coordinate_system"]["plan_reference_wall_id"]
    wall = next(surface for surface in aligned.spatial_result["surfaces"] if surface["id"] == reference)
    assert wall["vertices"][0][2] == pytest.approx(wall["vertices"][1][2], abs=1e-8)
    heading = np.asarray(aligned.transform["heading_rotation_scanit"])
    expected = ((np.asarray(original.cloud.points) - original.transform["translation"]) @ heading.T
                + aligned.transform["translation"])
    assert np.allclose(aligned.cloud.points, expected, atol=1e-7)


def test_surface_normals_point_into_the_room_and_match_vertex_winding(rect_result):
    centre = np.array(rect_result.spatial_result["bounds"]["max"]) / 2
    for s in rect_result.spatial_result["surfaces"]:
        v = np.array(s["vertices"])
        n = np.array(s["normal"])
        assert np.dot(n, centre - v.mean(axis=0)) > 0, s["id"]
        # Normal de los vértices por la regla de la mano derecha (Newell).
        newell = sum(np.cross(v[i], v[(i + 1) % len(v)]) for i in range(len(v)))
        assert np.dot(newell / np.linalg.norm(newell), n) > 0.99, s["id"]


def test_mesh_and_cloud_are_produced_in_the_output_frame(rect_result):
    mesh, cloud = rect_result.mesh, rect_result.cloud
    assert len(mesh.triangles) > 100 and len(cloud.points) > 500
    points = np.asarray(cloud.points)
    # Recortada a la envolvente de las superficies (más un margen): no quedan atípicos lejanos.
    assert points.min(axis=0)[[0, 2]].min() > -0.5 and points.max(axis=0)[1] < HEIGHT + 0.5
    assert np.asarray(mesh.vertices).max(axis=0)[1] < HEIGHT + 0.5


def test_unscaled_geometry_is_flagged_and_keeps_arbitrary_units(settings):
    colmap, colors, images, frames = scene(RECT)
    r = process_geometry(colmap, colors, images, frames, None, settings)
    assert r.spatial_result["coordinate_system"]["unit"] == "arbitrary_unit"
    assert {w["code"] for w in r.warnings} == {"UNSCALED_GEOMETRY"}
    assert r.transform["scale_applied"] is False
    assert r.dimensions["room_height"] == pytest.approx(HEIGHT * S, rel=0.03)


def test_l_shaped_room_keeps_per_wall_dimensions(settings):
    colmap, colors, images, frames = scene(L_SHAPE)
    r = process_geometry(colmap, colors, images, frames, 1 / S, settings)
    assert len(by_kind(r, "wall")) == 6
    lengths = sorted(w["length"] for w in r.dimensions["wall_lengths"])
    assert lengths == pytest.approx(sorted([4, 2, 2, 3, 2, 5]), rel=0.04)
    assert r.quality["corner_count"] == 6


def _without_ceiling():
    colmap, colors, images, frames = scene(RECT)
    ark_y = (colmap @ RW)[:, 1] - (TW @ RW)[1]      # y del mundo ARKit (× S)
    keep = ark_y / S < HEIGHT - 0.3
    return colmap[keep], colors[keep], images, frames


def test_missing_ceiling_is_inferred_and_flagged(settings):
    colmap, colors, images, frames = _without_ceiling()
    r = process_geometry(colmap, colors, images, frames, 1 / S, settings)
    ceiling = by_kind(r, "ceiling")
    assert len(ceiling) == 1 and ceiling[0]["inferred"] is True
    assert {"NO_CEILING_DETECTED", "CEILING_INFERRED"} <= {w["code"] for w in r.warnings}
    assert r.quality["shell"]["ceiling_inferred"] is True
    assert r.dimensions["room_height"] == pytest.approx(HEIGHT, abs=0.4)   # aproximada: viene de la nube
    assert not by_kind(r, "floor")[0].get("inferred")


def test_missing_ceiling_without_shell_is_a_warning_not_an_invented_surface(settings):
    colmap, colors, images, frames = _without_ceiling()
    r = process_geometry(colmap, colors, images, frames, 1 / S, replace(settings, shell_enabled=False))
    assert not by_kind(r, "ceiling") and r.dimensions["room_height"] is None
    assert "NO_CEILING_DETECTED" in {w["code"] for w in r.warnings}
    assert by_kind(r, "floor")


def test_unscanned_wall_is_inferred_and_the_room_is_closed(settings):
    # No se escaneó la pared x = 4: la habitación debe seguir siendo un cuarto cerrado.
    colmap, colors, images, frames = scene(RECT, keep=lambda p: p[:, 0] < 3.97)
    r = process_geometry(colmap, colors, images, frames, 1 / S, settings)
    walls = by_kind(r, "wall")
    assert len(walls) == 4 and sum(1 for w in walls if w.get("inferred")) == 1
    assert {"WALLS_INFERRED"} <= {w["code"] for w in r.warnings}
    assert r.quality["corner_count"] == 4 and r.quality["shell"]["walls_inferred"] == 1
    inferred = next(w for w in walls if w.get("inferred"))
    # La pared inferida cae donde acaba lo escaneado: a 4 m de la pared opuesta y perpendicular a las vecinas.
    n = np.array(inferred["normal"])
    opposite = next(w for w in walls if w is not inferred and np.dot(w["normal"], n) < -0.9)
    gap = abs(np.dot(np.array(opposite["vertices"][0]) - np.array(inferred["vertices"][0]), n))
    assert gap == pytest.approx(4.0, abs=0.35)
    neighbours = [w for w in walls if w is not inferred and abs(np.dot(w["normal"], n)) < 0.2]
    assert len(neighbours) == 2
    lengths = sorted(w["length"] for w in r.dimensions["wall_lengths"])
    assert lengths == pytest.approx([4, 4, 5, 5], rel=0.1)
    assert {w["endpoints"] for w in r.dimensions["wall_lengths"]} == {"inferred", "corners"}
    # El polígono del suelo coincide con el de las paredes: la habitación es un solo cuarto cerrado.
    floor = by_kind(r, "floor")[0]
    assert len(floor["vertices"]) == 4
    assert polygon_area([(v[0], v[2]) for v in floor["vertices"]]) == pytest.approx(20, rel=0.12)


def test_wall_alignment_switch_straightens_a_skewed_room_and_says_so(settings):
    # Habitación con una esquina de 80°: sin el interruptor se respeta lo observado; con él, 90° y un aviso.
    skewed = [(0, 0), (4, 0), (4.6, 5), (0, 5)]
    colmap, colors, images, frames = scene(skewed)
    plain = process_geometry(colmap, colors, images, frames, 1 / S, settings)
    aligned = process_geometry(colmap, colors, images, frames, 1 / S, replace(settings, shell_orthogonalize_deg=20.0))
    assert plain.quality["shell"]["alignment"] is None and "WALLS_ALIGNED" not in {w["code"] for w in plain.warnings}
    info = aligned.quality["shell"]["alignment"]
    assert info is not None and info["snapped"] and "WALLS_ALIGNED" in {w["code"] for w in aligned.warnings}
    normals = [np.array(w["normal"])[[0, 2]] for w in by_kind(aligned, "wall")]
    for b in normals:                       # cada pared es perpendicular o paralela a la primera
        dot = abs(float(normals[0] @ b))
        assert min(dot, abs(1 - dot)) < 1e-6


def test_closed_shell_surfaces_share_their_corners(rect_result):
    floor = by_kind(rect_result, "floor")[0]["vertices"]
    corners = {tuple(round(c, 6) for c in (p["position"][0], p["position"][2]))
               for p in rect_result.spatial_result["measurement_points"] if p["id"].endswith("-floor")}
    assert {(round(v[0], 6), round(v[2], 6)) for v in floor} == corners
    for wall in by_kind(rect_result, "wall"):
        base = {(round(v[0], 6), round(v[2], 6)) for v in wall["vertices"][:2]}
        assert base <= corners


def test_explicit_errors(settings):
    colmap, colors, images, frames = scene(RECT)
    with pytest.raises(PipelineError) as exc:
        process_geometry(colmap[:100], colors[:100], images, frames, 1 / S, settings)
    assert exc.value.error_code == "POINT_CLOUD_TOO_SMALL"
    with pytest.raises(PipelineError) as exc:
        process_geometry(colmap, colors, images[:2], frames, 1 / S, settings)
    assert exc.value.error_code == "GRAVITY_NOT_ESTIMABLE"
    scrambled = []
    for i, f in enumerate(frames):        # orientaciones ARKit incoherentes con COLMAP
        m = np.array(f["camera_transform"]["values"])
        m[:3, :3] = rot("y", 37 * i) @ m[:3, :3]
        scrambled.append(dict(f, camera_transform={"values": m.tolist()}))
    with pytest.raises(PipelineError) as exc:
        process_geometry(colmap, colors, images, scrambled, 1 / S, settings)
    assert exc.value.error_code == "GRAVITY_INCONSISTENT"


def test_result_is_json_serialisable(rect_result):
    json.dumps(rect_result.summary())
