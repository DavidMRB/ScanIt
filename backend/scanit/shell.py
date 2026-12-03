"""Envolvente cerrada de la habitación a partir de los planos de pared.

Las paredes detectadas por RANSAC son rectas en el plano horizontal (x, z) con una
extensión observada. Este módulo las une en un polígono cerrado: cada esquina es la
intersección de dos planos vecinos y los lados que no se observaron se **infieren**
(y se marcan como tales). Es geometría 2D pura; `geometry.py` la lleva a 3D con las
alturas de suelo y techo.

Convenciones (plano (x, z), ejes de `scanit-right-handed-y-up`):

* Cada pared lleva la normal `n` hacia el **interior** y la recta `n·p + d = 0`.
* Su dirección de recorrido es `t = (n_z, -n_x)`, de modo que el interior queda a la
  izquierda de `t` (`n = rot90(t)`). Recorrer las paredes en ese sentido da un polígono
  antihorario en (x, z), el mismo que usa `geometry.py` para el techo.
* `lo` y `hi` son las coordenadas, a lo largo de `t`, de los extremos observados.

Algoritmo
---------
1. **Duplicados.** Dos paredes casi paralelas, con la misma orientación y extensiones
   solapadas describen la misma pared (p. ej. un mueble delante): se conserva la de más
   puntos de apoyo.
2. **Esquinas reales.** Para cada par de paredes no paralelas se calcula la intersección;
   si cae cerca del extremo final de una y del extremo inicial de la otra, es una esquina
   candidata. Se aceptan por orden de menor coste, una por extremo.
3. **Tramos.** Las esquinas encadenan las paredes en tramos abiertos o en un ciclo.
4. **Cierre.** Los extremos abiertos se unen en sentido antihorario: dos paredes opuestas
   (casi antiparalelas) se cierran con un lado perpendicular colocado entre sus extremos;
   si no, se prolongan hasta su intersección; y si tampoco, se unen con un lado directo.
   Todo lado añadido lleva `inferred = True`.

Es una envolvente de un solo polígono simple; no detecta huecos interiores ni columnas.
Si hay menos de `shell_min_walls` paredes útiles o el resultado no es un polígono válido,
devuelve `None` y el llamador conserva el comportamiento anterior.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from .config import Settings


@dataclass
class WallLine:
    """Pared detectada en el plano (x, z)."""
    n: np.ndarray        # normal unitaria hacia el interior
    d: float             # n·p + d = 0
    lo: float            # extremo inicial observado (coordenada a lo largo de `t`)
    hi: float            # extremo final observado
    support: int         # puntos de apoyo
    index: int           # posición en la lista de entrada


@dataclass
class ShellEdge:
    """Lado del polígono: pared detectada o lado inferido."""
    n: np.ndarray
    d: float
    inferred: bool
    source: int | None   # `WallLine.index` si procede de una pared detectada
    end_point: np.ndarray | None = None   # extremo final conocido (respaldo si dos lados son paralelos)


@dataclass
class ShellResult:
    edges: list[ShellEdge]
    vertices: np.ndarray                       # (k, 2); vértice k = inicio del lado k
    merged: list[tuple[int, int]] = field(default_factory=list)   # (descartada, conservada)
    unused: list[int] = field(default_factory=list)               # paredes que no entraron
    warnings: list[dict[str, str]] = field(default_factory=list)

    @property
    def area(self) -> float:
        return polygon_area(self.vertices)


def tangent(n: np.ndarray) -> np.ndarray:
    return np.array([n[1], -n[0]])


def point_on(n: np.ndarray, d: float, s: float) -> np.ndarray:
    """Punto de la recta `n·p + d = 0` con coordenada `s` a lo largo de `t`."""
    return -d * n + s * tangent(n)


def intersect(n1: np.ndarray, d1: float, n2: np.ndarray, d2: float) -> np.ndarray | None:
    matrix = np.array([n1, n2])
    if abs(np.linalg.det(matrix)) < 1e-9:
        return None
    return np.linalg.solve(matrix, -np.array([d1, d2]))


def polygon_area(vertices: np.ndarray) -> float:
    """Área con signo (positiva si es antihoraria en (x, z))."""
    x, z = vertices[:, 0], vertices[:, 1]
    return 0.5 * float(np.sum(x * np.roll(z, -1) - np.roll(x, -1) * z))


def _cross(a: np.ndarray, b: np.ndarray) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


def _detected_edge(wall: WallLine) -> ShellEdge:
    return ShellEdge(wall.n, wall.d, False, wall.index, point_on(wall.n, wall.d, wall.hi))


def _merge_duplicates(walls: list[WallLine], settings: Settings) -> tuple[list[WallLine], list[tuple[int, int]]]:
    cos_dup = np.cos(np.radians(settings.shell_duplicate_angle_deg))
    ranked = sorted(walls, key=lambda w: -w.support)
    kept: list[WallLine] = []
    merged: list[tuple[int, int]] = []
    for wall in ranked:
        duplicate_of = None
        for other in kept:
            if wall.n @ other.n < cos_dup:
                continue
            t = tangent(other.n)
            ends = [point_on(wall.n, wall.d, wall.lo) @ t, point_on(wall.n, wall.d, wall.hi) @ t]
            overlap = min(other.hi, max(ends)) - max(other.lo, min(ends))
            smaller = min(other.hi - other.lo, abs(ends[1] - ends[0]))
            if smaller > 0 and overlap >= settings.shell_duplicate_overlap_ratio * smaller:
                duplicate_of = other
                break
        if duplicate_of is None:
            kept.append(wall)
        else:
            merged.append((wall.index, duplicate_of.index))
    return sorted(kept, key=lambda w: w.index), merged


def _corner_candidates(walls: list[WallLine], gap_max: float, sin_min: float):
    out = []
    for i, a in enumerate(walls):
        ta = tangent(a.n)
        for j, b in enumerate(walls):
            if i == j:
                continue
            tb = tangent(b.n)
            if abs(_cross(ta, tb)) < sin_min:
                continue
            p = intersect(a.n, a.d, b.n, b.d)
            if p is None:
                continue
            cost = abs(p @ ta - a.hi) + abs(p @ tb - b.lo)
            if cost <= gap_max:
                out.append((cost, i, j))
    return sorted(out)


def snap_walls_to_axes(walls: list[WallLine], settings: Settings) -> tuple[list[WallLine], dict | None]:
    """Endereza las paredes casi ortogonales: calcula la dirección dominante módulo 90° (media ponderada por
    puntos de apoyo) y gira a ella las paredes que se desvían menos de `shell_orthogonalize_deg`. Cada pared
    girada conserva el punto medio de su extensión observada. Las que se desvían más se dejan como están
    (habitaciones realmente irregulares). Devuelve las paredes y un resumen, o `None` si está desactivado."""
    tolerance = settings.shell_orthogonalize_deg
    if tolerance <= 0 or len(walls) < 2:
        return walls, None
    angles = np.array([np.arctan2(w.n[1], w.n[0]) for w in walls])
    weights = np.array([max(w.support, 1) for w in walls], dtype=float)
    dominant = float(np.angle(np.sum(weights * np.exp(4j * angles))) / 4)      # módulo 90°
    result: list[WallLine] = []
    snapped: list[dict] = []
    kept: list[dict] = []
    for wall, angle in zip(walls, angles):
        target = dominant + np.round((angle - dominant) / (np.pi / 2)) * (np.pi / 2)
        deviation = float(np.degrees(angle - target))
        if abs(deviation) > tolerance:
            result.append(wall)
            kept.append({"index": wall.index, "deviation_deg": round(deviation, 2)})
            continue
        n = np.array([np.cos(target), np.sin(target)])
        low, high = point_on(wall.n, wall.d, wall.lo), point_on(wall.n, wall.d, wall.hi)
        t = tangent(n)
        lo, hi = sorted((float(low @ t), float(high @ t)))
        result.append(WallLine(n, float(-(n @ (0.5 * (low + high)))), lo, hi, wall.support, wall.index))
        snapped.append({"index": wall.index, "deviation_deg": round(deviation, 2)})
    return result, {"dominant_yaw_deg": round(float(np.degrees(dominant) % 90), 2), "snapped": snapped, "kept": kept}


def _close_gap(a: WallLine, b: WallLine, settings: Settings, gap_max: float, sin_min: float,
               cloud_xz: np.ndarray | None = None) -> list[ShellEdge]:
    """Lados que cierran el hueco entre el extremo final de `a` y el inicial de `b`."""
    ta, tb = tangent(a.n), tangent(b.n)
    end = point_on(a.n, a.d, a.hi)
    start = point_on(b.n, b.d, b.lo)
    if ta @ tb <= -np.cos(np.radians(settings.shell_parallel_angle_deg)):
        # Paredes opuestas: lado perpendicular a `a`, a mitad de camino entre los dos extremos.
        n = -ta
        s_cap = 0.5 * (end @ ta + start @ ta)
        if settings.shell_cap_from_cloud and cloud_xz is not None and len(cloud_xz) > 0:
            # Las paredes vecinas se vieron a medias, pero la habitación sigue hasta donde llega la nube.
            s_cap = max(s_cap, float(np.percentile(cloud_xz @ ta, settings.shell_cap_percentile)))
        anchor = end + ta * (s_cap - end @ ta)
        return [ShellEdge(n, float(-(n @ anchor)), True, None, anchor)]
    p = intersect(a.n, a.d, b.n, b.d) if abs(_cross(ta, tb)) >= sin_min else None
    if p is not None and abs(p @ ta - a.hi) + abs(p @ tb - b.lo) <= 2 * gap_max:
        return []                                     # prolongadas se cortan: esquina directa
    direction = start - end
    length = float(np.linalg.norm(direction))
    if length < 1e-9:
        return []
    u = direction / length
    n = np.array([-u[1], u[0]])
    return [ShellEdge(n, float(-(n @ end)), True, None, start)]


def build_shell(walls: list[WallLine], diag: float, settings: Settings,
                cloud_xz: np.ndarray | None = None) -> ShellResult | None:
    """Polígono cerrado de la habitación o `None` si no hay datos suficientes. `cloud_xz` (puntos (x, z) de
    la nube limpia) permite colocar los lados inferidos donde acaba lo escaneado."""
    sin_min = float(np.sin(np.radians(settings.corner_min_angle_deg)))
    gap_max = settings.shell_corner_gap_ratio * diag
    kept, merged = _merge_duplicates(walls, settings)
    warnings: list[dict[str, str]] = []
    if len(kept) < settings.shell_min_walls:
        return None

    # Esquinas reales: un sucesor y un predecesor como máximo por pared.
    succ: dict[int, int] = {}
    pred: dict[int, int] = {}
    for _, i, j in _corner_candidates(kept, gap_max, sin_min):
        if i not in succ and j not in pred:
            succ[i], pred[j] = j, i

    # Tramos y ciclos.
    visited: set[int] = set()
    pieces: list[list[int]] = []
    for start in range(len(kept)):
        if start in pred or start in visited:
            continue
        piece, node = [], start
        while node is not None and node not in visited:
            visited.add(node)
            piece.append(node)
            node = succ.get(node)
        pieces.append(piece)
    cycles: list[list[int]] = []
    for start in range(len(kept)):
        if start in visited:
            continue
        cycle, node = [], start
        while node not in visited:
            visited.add(node)
            cycle.append(node)
            node = succ[node]
        cycles.append(cycle)

    ring: list[tuple[int | None, ShellEdge]] = []   # (índice en `kept`, lado)
    unused: list[int] = []
    if cycles and not pieces:
        best = max(cycles, key=len)
        unused = [kept[k].index for c in cycles if c is not best for k in c]
        order = best
        for k in order:
            ring.append((k, _detected_edge(kept[k])))
    else:
        unused = [kept[k].index for c in cycles for k in c]
        if not pieces:
            return None
        centroid = np.mean([point_on(w.n, w.d, 0.5 * (w.lo + w.hi)) for w in kept], axis=0)

        def angle(piece: list[int]) -> float:
            w = kept[piece[0]]
            p = point_on(w.n, w.d, w.lo) - centroid
            return float(np.arctan2(p[1], p[0]))

        pieces.sort(key=angle)
        for idx, piece in enumerate(pieces):
            for k in piece:
                ring.append((k, _detected_edge(kept[k])))
            following = pieces[(idx + 1) % len(pieces)]
            ring.extend((None, edge) for edge in
                        _close_gap(kept[piece[-1]], kept[following[0]], settings, gap_max, sin_min, cloud_xz))

    edges = [edge for _, edge in ring]
    if len(edges) < 3:
        return None
    vertices = []
    for k, edge in enumerate(edges):
        previous = edges[k - 1]
        p = intersect(previous.n, previous.d, edge.n, edge.d)
        if p is None:   # lados consecutivos paralelos: extremo conocido del anterior
            p = previous.end_point
        vertices.append(p)
    vertices_array = np.array(vertices)
    if polygon_area(vertices_array) <= 0:
        return None
    if any(w[0] is None for w in ring):
        warnings.append({"code": "WALLS_INFERRED",
                         "message": f"{sum(1 for e in edges if e.inferred)} pared(es) no se observaron y se infirieron "
                                    "cerrando la habitación; sus dimensiones son aproximadas."})
    if merged:
        warnings.append({"code": "WALLS_MERGED",
                         "message": f"{len(merged)} plano(s) casi paralelo(s) se fusionaron con otra pared."})
    if unused:
        warnings.append({"code": "WALLS_NOT_IN_SHELL",
                         "message": f"{len(unused)} pared(es) no se pudieron unir a la habitación."})
    return ShellResult(edges, vertices_array, merged, unused, warnings)


def rectangular_shell(shell: ShellResult, lines: list[WallLine], diag: float, settings: Settings,
                      cloud_xz: np.ndarray) -> tuple[ShellResult, dict | None]:
    """Regulariza un recinto de cuatro lados observados si todos admiten el ajuste."""
    sources = {edge.source for edge in shell.edges}
    if len(shell.edges) != 4 or len(sources) != 4 or None in sources:
        return shell, None
    room_lines = [line for line in lines if line.index in sources]
    snapped, alignment = snap_walls_to_axes(room_lines, settings)
    if not alignment or alignment["kept"]:
        return shell, None
    candidate = build_shell(snapped, diag, settings, cloud_xz)
    if candidate is None or len(candidate.edges) != 4 or {e.source for e in candidate.edges} != sources:
        return shell, None
    if not all(np.isclose(edge.n @ candidate.edges[index - 1].n, 0.0)
               for index, edge in enumerate(candidate.edges)):
        return shell, None
    return replace(candidate, merged=shell.merged, unused=shell.unused, warnings=shell.warnings), alignment


def triangulate(vertices: np.ndarray) -> list[tuple[int, int, int]]:
    """Triangula un polígono simple antihorario en (x, z) por recorte de orejas.

    Devuelve índices con el mismo sentido (antihorario). Lanza `ValueError` si el polígono
    no es simple o está degenerado."""
    count = len(vertices)
    if count < 3:
        raise ValueError("Un polígono necesita al menos 3 vértices.")
    if polygon_area(vertices) <= 0:
        raise ValueError("El polígono debe ser antihorario.")
    remaining = list(range(count))
    triangles: list[tuple[int, int, int]] = []

    def inside(p, a, b, c) -> bool:
        return (_cross(b - a, p - a) >= -1e-12 and _cross(c - b, p - b) >= -1e-12
                and _cross(a - c, p - c) >= -1e-12)

    guard = 0
    while len(remaining) > 3:
        guard += 1
        if guard > count * count:
            raise ValueError("No se pudo triangular el polígono (¿se cruza consigo mismo?).")
        for pos in range(len(remaining)):
            i0, i1, i2 = remaining[pos - 1], remaining[pos], remaining[(pos + 1) % len(remaining)]
            a, b, c = vertices[i0], vertices[i1], vertices[i2]
            if _cross(b - a, c - b) <= 1e-12:
                continue                                  # vértice cóncavo o colineal
            if any(inside(vertices[o], a, b, c) for o in remaining if o not in (i0, i1, i2)):
                continue
            triangles.append((i0, i1, i2))
            remaining.pop(pos)
            break
        else:
            # Solo quedan vértices colineales: se descarta el primero.
            remaining.pop(0)
    triangles.append((remaining[0], remaining[1], remaining[2]))
    return triangles
