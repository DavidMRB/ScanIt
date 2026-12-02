"""Envolvente cerrada de la habitación (`scanit/shell.py`): geometría 2D pura, sin nubes de puntos.

Las paredes se definen por sus esquinas con el polígono antihorario en (x, z); la normal interior
de cada lado queda a su izquierda."""

import numpy as np
import pytest

from scanit.config import Settings
from scanit.shell import WallLine, build_shell, polygon_area, rectangular_shell, tangent, triangulate

SETTINGS = Settings()
DIAG = 8.0


def wall_from_segment(a, b, index, support=1000, trim=0.0):
    """Pared recta de `a` a `b` (sentido antihorario): normal interior a la izquierda."""
    a, b = np.array(a, dtype=float), np.array(b, dtype=float)
    t = (b - a) / np.linalg.norm(b - a)
    n = np.array([-t[1], t[0]])                      # rot90 antihorario de t
    assert np.allclose(tangent(n), t)                # coherente con la convención de shell.py
    d = float(-(n @ a))
    return WallLine(n, d, float(a @ t) + trim, float(b @ t) - trim, support, index)


def walls_of(polygon, **kw):
    ring = list(zip(polygon, polygon[1:] + polygon[:1]))
    return [wall_from_segment(a, b, i, **kw) for i, (a, b) in enumerate(ring)]


RECT = [(0, 0), (4, 0), (4, 5), (0, 5)]
L_SHAPE = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 5), (0, 5)]


def test_four_walls_close_into_the_rectangle_without_inventing_anything():
    shell = build_shell(walls_of(RECT), DIAG, SETTINGS)
    assert shell is not None and not any(e.inferred for e in shell.edges)
    assert shell.area == pytest.approx(20)
    assert {tuple(np.round(v, 6)) for v in shell.vertices} == {(0, 0), (4, 0), (4, 5), (0, 5)}
    assert shell.warnings == [] and shell.merged == [] and shell.unused == []


def test_walls_that_stop_short_of_the_corners_still_meet_at_the_plane_intersection():
    # Cada pared se observó solo en su parte central: las esquinas salen de cortar los planos.
    shell = build_shell(walls_of(RECT, trim=0.4), DIAG, SETTINGS)
    assert shell is not None and not any(e.inferred for e in shell.edges)
    assert {tuple(np.round(v, 6)) for v in shell.vertices} == {(0, 0), (4, 0), (4, 5), (0, 5)}


def test_a_missing_wall_is_inferred_perpendicular_between_the_opposite_walls():
    walls = [w for w in walls_of(RECT) if w.index != 1]              # falta la pared x = 4
    shell = build_shell(walls, DIAG, SETTINGS)
    assert shell is not None
    inferred = [e for e in shell.edges if e.inferred]
    assert len(inferred) == 1 and inferred[0].source is None
    assert shell.area == pytest.approx(20, rel=0.02)                   # el cierre cae donde acaban las paredes
    assert abs(inferred[0].n @ [1, 0]) == pytest.approx(1.0, abs=1e-6)  # perpendicular a las vecinas
    assert [w["code"] for w in shell.warnings] == ["WALLS_INFERRED"]


def test_two_walls_are_not_enough_to_invent_a_room():
    walls = [w for w in walls_of(RECT) if w.index in (0, 3)]
    assert build_shell(walls, DIAG, SETTINGS) is None


def test_a_duplicate_plane_is_merged_into_the_better_supported_wall():
    walls = walls_of(RECT)
    # Plano casi paralelo y con la misma orientación que la pared z = 5, pero 0,8 por delante y con menos apoyo.
    front = wall_from_segment((4, 4.2), (0, 4.2), 9, support=100)
    shell = build_shell(walls + [front], DIAG, SETTINGS)
    assert shell is not None and shell.merged == [(9, 2)]
    assert shell.area == pytest.approx(20)
    assert "WALLS_MERGED" in {w["code"] for w in shell.warnings}


def test_a_concave_room_keeps_every_wall():
    shell = build_shell(walls_of(L_SHAPE), DIAG, SETTINGS)
    assert shell is not None and len(shell.edges) == 6 and not any(e.inferred for e in shell.edges)
    assert shell.area == pytest.approx(14)
    assert shell.merged == []        # paredes paralelas con la misma orientación pero extensiones distintas


@pytest.mark.parametrize("polygon, applied", [
    ([(0, 0), (4, 0), (4.1, 5), (0, 5)], True),
    ([(0, 0), (4, 0), (2.5, 4), (0, 4)], False),
    (L_SHAPE, False),
])
def test_rectangular_preset_only_adjusts_a_compatible_observed_room(polygon, applied):
    from dataclasses import replace

    settings = replace(SETTINGS, shell_orthogonalize_deg=10.0)
    walls = walls_of(polygon)
    original = build_shell(walls, DIAG, settings)
    result, alignment = rectangular_shell(original, walls, DIAG, settings, np.asarray(polygon))
    assert bool(alignment) is applied
    if applied:
        assert all(abs(edge.n @ result.edges[index - 1].n) < 1e-8 for index, edge in enumerate(result.edges))
    else:
        assert result is original


def _inside(polygon, point):
    ok = False
    for (x1, z1), (x2, z2) in zip(polygon, np.roll(polygon, -1, axis=0)):
        if (z1 > point[1]) != (z2 > point[1]) and point[0] < (x2 - x1) * (point[1] - z1) / (z2 - z1) + x1:
            ok = not ok
    return ok


@pytest.mark.parametrize("polygon", [RECT, L_SHAPE])
def test_the_polygon_is_counterclockwise_with_normals_pointing_inside(polygon):
    shell = build_shell(walls_of(polygon), DIAG, SETTINGS)
    assert polygon_area(shell.vertices) > 0
    for k, edge in enumerate(shell.edges):
        midpoint = 0.5 * (shell.vertices[k] + shell.vertices[(k + 1) % len(shell.vertices)])
        assert _inside(shell.vertices, midpoint + 0.01 * edge.n), f"lado {k}: la normal no mira al interior"
        assert not _inside(shell.vertices, midpoint - 0.01 * edge.n), f"lado {k}"


def test_too_few_walls_gives_no_shell():
    assert build_shell(walls_of(RECT)[:2], DIAG, SETTINGS) is None
    assert build_shell([], DIAG, SETTINGS) is None


def _rotated(polygon_walls, index, degrees):
    """Gira la normal de una pared `degrees` conservando el punto medio de su extensión."""
    from scanit.shell import point_on
    wall = polygon_walls[index]
    low, high = point_on(wall.n, wall.d, wall.lo), point_on(wall.n, wall.d, wall.hi)
    angle = np.arctan2(wall.n[1], wall.n[0]) + np.radians(degrees)
    n = np.array([np.cos(angle), np.sin(angle)])
    t = tangent(n)
    lo, hi = sorted((float(low @ t), float(high @ t)))
    polygon_walls[index] = WallLine(n, float(-(n @ (0.5 * (low + high)))), lo, hi, wall.support, wall.index)


def test_axis_alignment_is_off_by_default_and_straightens_slightly_skewed_walls():
    from dataclasses import replace
    from scanit.shell import snap_walls_to_axes
    walls = walls_of(RECT)
    _rotated(walls, 0, 14)                                    # una pared 14° torcida
    _rotated(walls, 2, -6)
    assert snap_walls_to_axes(walls, SETTINGS) == (walls, None)             # por defecto no hace nada
    skewed = build_shell(walls, DIAG, SETTINGS)
    angles = [np.degrees(np.arccos(np.clip(a @ b, -1, 1))) for a, b in zip((e.n for e in skewed.edges), (e.n for e in skewed.edges[1:] + skewed.edges[:1]))]
    assert max(abs(a - 90) for a in angles) > 5                              # sin alinear, las esquinas no son rectas

    aligned, info = snap_walls_to_axes(walls, replace(SETTINGS, shell_orthogonalize_deg=20.0))
    assert {e["index"] for e in info["snapped"]} == {0, 1, 2, 3} and info["kept"] == []
    shell = build_shell(aligned, DIAG, SETTINGS)
    normals = [e.n for e in shell.edges]
    for a, b in zip(normals, normals[1:] + normals[:1]):
        assert abs(a @ b) < 1e-9                                             # todas las esquinas, a 90°
    assert shell.area == pytest.approx(20, rel=0.12)


def test_axis_alignment_leaves_walls_beyond_the_tolerance_alone():
    from dataclasses import replace
    from scanit.shell import snap_walls_to_axes
    walls = walls_of(RECT)
    _rotated(walls, 1, 30)                                    # una pared realmente inclinada
    aligned, info = snap_walls_to_axes(walls, replace(SETTINGS, shell_orthogonalize_deg=20.0))
    assert [e["index"] for e in info["kept"]] == [1] and aligned[1] is walls[1]
    assert abs(info["kept"][0]["deviation_deg"]) > 20                          # medida respecto a la dirección dominante


def test_inferred_wall_can_reach_the_end_of_the_cloud():
    from dataclasses import replace
    # Falta la pared x = 4 y las vecinas solo se vieron hasta x = 3; la nube llega hasta x = 4.
    walls = [w for w in walls_of(RECT, trim=0.0) if w.index != 1]
    for k, wall in enumerate(walls):
        if wall.index == 0:                       # z = 0, de x = 0 a x = 4: se vio hasta x = 3
            walls[k] = WallLine(wall.n, wall.d, wall.lo, wall.hi - 1.0, wall.support, wall.index)
        elif wall.index == 2:                     # z = 5, recorrida de x = 4 a x = 0: se vio desde x = 3
            walls[k] = WallLine(wall.n, wall.d, wall.lo + 1.0, wall.hi, wall.support, wall.index)
    cloud = np.column_stack([np.linspace(0, 4, 200), np.full(200, 2.5)])
    default = build_shell(walls, DIAG, SETTINGS, cloud)
    reaching = build_shell(walls, DIAG, replace(SETTINGS, shell_cap_from_cloud=True), cloud)
    assert default.area == pytest.approx(15, rel=0.05)                       # a mitad de las paredes vistas
    assert reaching.area == pytest.approx(20, rel=0.05)                      # hasta donde llega la nube


def test_triangulation_covers_a_concave_polygon_exactly():
    vertices = np.array(L_SHAPE, dtype=float)
    triangles = triangulate(vertices)
    assert len(triangles) == len(vertices) - 2
    areas = [polygon_area(vertices[list(t)]) for t in triangles]
    assert all(a > 0 for a in areas)                                    # sentido antihorario conservado
    assert sum(areas) == pytest.approx(14)


def test_triangulation_rejects_clockwise_and_degenerate_polygons():
    with pytest.raises(ValueError):
        triangulate(np.array(RECT[::-1], dtype=float))
    with pytest.raises(ValueError):
        triangulate(np.array([(0, 0), (1, 0)], dtype=float))
