"""Procesamiento geométrico con Open3D (Task 009).

Entrada: nube de COLMAP (densa `fused.ply` si existe; si no, la nube dispersa
del SfM), poses de COLMAP, metadatos ARKit de los frames y el resultado de
escala de la Task 006c. Salida: nube y malla orientadas y escaladas, y un
`spatial_result` según `docs/contracts/spatial-result.md`.

Conversión de sistemas de coordenadas
-------------------------------------
* COLMAP: ejes de cámara OpenCV (x derecha, y abajo, z delante); el mundo de
  COLMAP tiene orientación y escala arbitrarias.
* ARKit: mundo alineado con la gravedad (y arriba), cámara con x derecha, y
  arriba, z hacia atrás. `scanit-right-handed-y-up` (x derecha, y arriba, z
  hacia el observador) conserva las convenciones de ARKit. La habitación
  puede tener además una rotación de rumbo alrededor de Y.
* Cámara OpenCV → cámara ARKit: `D = diag(1, -1, -1)`.
* Para cada frame, `G_i = M_i · D · R_w2c,i` (con `M_i` la rotación
  cámara-a-mundo de ARKit y `R_w2c,i` la de COLMAP) lleva el mundo COLMAP al
  mundo ARKit. Se promedia `G_i` sobre los frames (mínimos cuadrados sobre
  SO(3)); su dispersión mide la consistencia de la gravedad.
* Punto scanit = `scale_factor · H · G · p_colmap + offset`. `H` es la rotación
  de rumbo alrededor de Y (identidad si no se solicitó o no hay referencia).
  `scale_factor` viene de
  la Task 006c; sin escala vale 1 y las unidades son arbitrarias. `offset`
  coloca el suelo en `y = 0` y el mínimo de x y z en 0 (`reconstruction_origin`).

Los umbrales geométricos son relativos a la diagonal robusta de la nube, de
modo que valen igual con o sin escala métrica.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import open3d as o3d

from .config import Settings
from .pipeline_error import PipelineError
from .scale import quaternion_to_rotation
from .shell import ShellResult, WallLine, build_shell, rectangular_shell, snap_walls_to_axes

_D = np.diag([1.0, -1.0, -1.0])
_UP = np.array([0.0, 1.0, 0.0])


# --- Carga -----------------------------------------------------------------

def load_sparse_points(txt_dir: Path) -> tuple[np.ndarray, np.ndarray]:
    """Puntos y colores (0-1) de `points3D.txt` de COLMAP."""
    points, colors = [], []
    for line in (txt_dir / "points3D.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            parts = line.split()
            points.append([float(v) for v in parts[1:4]])
            colors.append([int(v) / 255 for v in parts[4:7]])
    return np.array(points).reshape(-1, 3), np.array(colors).reshape(-1, 3)


def load_cloud(workspace: Path, settings: Settings,
               dense_expected: bool = True) -> tuple[np.ndarray, np.ndarray, str, list[dict[str, str]]]:
    """Nube densa de MVS si existe y es suficiente; si no, la dispersa del SfM, con una advertencia
    explícita. Con `dense_expected=False` (modo "estructura": no se ejecutó el MVS a propósito) la nube
    dispersa es la esperada y no se avisa."""
    warnings: list[dict[str, str]] = []
    fused = workspace / "dense" / "fused.ply"
    if fused.is_file():
        pcd = o3d.io.read_point_cloud(str(fused))
        if len(pcd.points) >= settings.geometry_min_points:
            colors = np.asarray(pcd.colors) if pcd.has_colors() else np.full((len(pcd.points), 3), 0.7)
            return np.asarray(pcd.points), colors, "dense", warnings
        warnings.append({"code": "DENSE_CLOUD_TOO_SMALL",
                         "message": f"fused.ply tiene {len(pcd.points)} puntos; se usa la nube dispersa."})
    elif dense_expected:
        warnings.append({"code": "DENSE_CLOUD_NOT_AVAILABLE",
                         "message": "No hay reconstrucción densa (MVS omitido o no disponible); "
                                    "se usa la nube dispersa del SfM."})
    result = json.loads((workspace / "colmap_result.json").read_text(encoding="utf-8"))
    model_dir = Path(result["sfm"]["model_dir"])
    txt_dir = model_dir.parent / f"{model_dir.name}_txt"
    if not (txt_dir / "points3D.txt").is_file():
        raise PipelineError("SPARSE_POINTS_NOT_FOUND", f"No existe {txt_dir / 'points3D.txt'}.")
    points, colors = load_sparse_points(txt_dir)
    return points, colors, "sparse", warnings


# --- Orientación -----------------------------------------------------------

def estimate_gravity_rotation(images: list[dict[str, Any]], frames: list[dict[str, Any]]) -> tuple[np.ndarray, dict]:
    """Rotación COLMAP → mundo ARKit (y arriba) promediando `G_i` por frame."""
    by_id = {f["frame_id"]: f for f in frames}
    rotations = []
    for image in images:
        frame = by_id.get(image["frame_id"])
        if frame is None:
            continue
        m = np.array(frame["camera_transform"]["values"], dtype=np.float64)[:3, :3]
        rotations.append(m @ _D @ quaternion_to_rotation(image["qvec_wxyz"]))
    if len(rotations) < 3:
        raise PipelineError("GRAVITY_NOT_ESTIMABLE",
                            f"Se necesitan al menos 3 frames registrados con pose ARKit (hay {len(rotations)}).")
    u, _, vt = np.linalg.svd(np.sum(rotations, axis=0))
    g = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ vt))]) @ vt
    angles = np.degrees([np.arccos(np.clip((np.trace(r @ g.T) - 1) / 2, -1, 1)) for r in rotations])
    return g, {"frames_used": len(rotations), "mean_deg": float(angles.mean()), "max_deg": float(angles.max())}


def validate_gravity_rotation(images: list[dict[str, Any]], frames: list[dict[str, Any]],
                              settings: Settings) -> tuple[np.ndarray, dict]:
    rotation, spread = estimate_gravity_rotation(images, frames)
    if spread["mean_deg"] > settings.gravity_max_mean_spread_deg:
        raise PipelineError("GRAVITY_INCONSISTENT",
                            f"Las orientaciones ARKit y COLMAP no son coherentes (dispersión media "
                            f"{spread['mean_deg']:.1f}°, máximo {settings.gravity_max_mean_spread_deg}°).")
    return rotation, spread


# --- Utilidades ------------------------------------------------------------

def robust_diagonal(points: np.ndarray) -> float:
    lo, hi = np.percentile(points, [2, 98], axis=0)
    return float(np.linalg.norm(hi - lo))


def _fit_plane(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    centroid = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - centroid, full_matrices=False)
    return vt[2], centroid


def _hull_2d(xz: np.ndarray) -> np.ndarray:
    """Envolvente convexa (Andrew) en sentido antihorario en el plano (x, z)."""
    pts = sorted({(round(float(x), 9), round(float(z), 9)) for x, z in xz})
    if len(pts) < 3:
        return np.array(pts)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1])


# --- Planos ----------------------------------------------------------------

@dataclass
class Plane:
    normal: np.ndarray
    centroid: np.ndarray
    points: np.ndarray
    kind: str = "other"

    @property
    def d(self) -> float:
        return float(-self.normal @ self.centroid)


def _plane_from_points(points: np.ndarray) -> Plane:
    normal, centroid = _fit_plane(points)
    return Plane(normal, centroid, points)


def detect_planes(points: np.ndarray, diag: float, settings: Settings) -> list[Plane]:
    """RANSAC iterativo (Open3D) con reajuste por mínimos cuadrados y fusión de
    planos casi coincidentes."""
    o3d.utility.random.seed(settings.geometry_seed)
    remaining = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    total = len(points)
    planes: list[Plane] = []
    for _ in range(settings.plane_max_count):
        if len(remaining.points) < max(3, settings.plane_min_inlier_ratio * total):
            break
        _, inliers = remaining.segment_plane(settings.plane_distance_ratio * diag, 3,
                                             settings.plane_ransac_iterations)
        if len(inliers) < settings.plane_min_inlier_ratio * total:
            break
        planes.append(_plane_from_points(np.asarray(remaining.points)[inliers]))
        remaining = remaining.select_by_index(inliers, invert=True)

    cos_merge = np.cos(np.radians(settings.plane_merge_angle_deg))
    merged = True
    while merged:
        merged = False
        for i in range(len(planes)):
            for j in range(i + 1, len(planes)):
                a, b = planes[i], planes[j]
                if (abs(a.normal @ b.normal) >= cos_merge
                        and abs(a.normal @ b.centroid + a.d) <= settings.plane_merge_distance_ratio * diag
                        and abs(b.normal @ a.centroid + b.d) <= settings.plane_merge_distance_ratio * diag):
                    planes[i] = _plane_from_points(np.vstack([a.points, b.points]))
                    del planes[j]
                    merged = True
                    break
            if merged:
                break
    return planes


def classify_planes(planes: list[Plane], settings: Settings) -> None:
    """Etiqueta cada plano (`horizontal`, `vertical`, `other`) y lo ajusta a la
    gravedad: normal exactamente vertical u horizontal."""
    tol = np.radians(settings.plane_orientation_tolerance_deg)
    for plane in planes:
        ny = abs(plane.normal[1])
        if ny >= np.cos(tol):
            plane.kind = "horizontal"
            plane.normal = np.array([0.0, np.sign(plane.normal[1]), 0.0])
        elif ny <= np.sin(tol):
            plane.kind = "vertical"
            n = np.array([plane.normal[0], 0.0, plane.normal[2]])
            plane.normal = n / np.linalg.norm(n)
        else:
            plane.kind = "other"


# --- Resultado -------------------------------------------------------------

@dataclass
class GeometryResult:
    spatial_result: dict[str, Any]
    dimensions: dict[str, Any]
    quality: dict[str, Any]
    transform: dict[str, Any]
    warnings: list[dict[str, str]] = field(default_factory=list)
    cloud: Any = None
    mesh: Any = None

    def summary(self) -> dict[str, Any]:
        return {"spatial_result": self.spatial_result, "dimensions": self.dimensions, "quality": self.quality,
                "transform": self.transform, "warnings": self.warnings}


def _vertices_hull(hull: np.ndarray, y: float, upward: bool) -> list[list[float]]:
    """Polígono horizontal con la normal pedida (+y suelo, -y techo)."""
    ring = [[float(x), y, float(z)] for x, z in hull]
    # `_hull_2d` es antihorario en (x, z); visto desde +y eso da normal -y.
    return ring[::-1] if upward else ring


def process_geometry(points: np.ndarray, colors: np.ndarray, images: list[dict[str, Any]],
                     frames: list[dict[str, Any]], scale_factor: float | None, settings: Settings,
                     source: str = "dense", warnings: list[dict[str, str]] | None = None,
                     build_mesh: bool | None = None, *, room_shape: str | None = None) -> GeometryResult:
    """`build_mesh` (por defecto `settings.geometry_build_mesh`) controla la malla de Poisson: el modo
    "estructura" no la necesita."""
    warnings = list(warnings or [])
    if len(points) < settings.geometry_min_points:
        raise PipelineError("POINT_CLOUD_TOO_SMALL",
                            f"La nube tiene {len(points)} puntos (mínimo {settings.geometry_min_points}).")

    # 1. Orientación (gravedad) y escala.
    g, spread = validate_gravity_rotation(images, frames, settings)
    factor = scale_factor if scale_factor else 1.0
    pts = factor * (points @ g.T)
    # Centros de cámara en el mismo sistema que la nube; están dentro de la
    # habitación y sirven para orientar normales de paredes y de la malla.
    cameras = factor * np.array([-quaternion_to_rotation(i["qvec_wxyz"]).T @ np.array(i["tvec"])
                                 for i in images]) @ g.T

    # 2. Limpieza.
    diag = robust_diagonal(pts)
    if diag <= 0:
        raise PipelineError("POINT_CLOUD_DEGENERATE", "La nube no tiene extensión.")
    pcd = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pts))
    pcd.colors = o3d.utility.Vector3dVector(colors)
    before = len(pcd.points)
    pcd, _ = pcd.remove_statistical_outlier(settings.outlier_neighbors, settings.outlier_std_ratio)
    after_outliers = len(pcd.points)
    pcd = pcd.voxel_down_sample(settings.geometry_voxel_ratio * diag)
    if len(pcd.points) < settings.geometry_min_points:
        raise PipelineError("POINT_CLOUD_TOO_SMALL",
                            f"Tras limpiar quedan {len(pcd.points)} puntos (mínimo {settings.geometry_min_points}).")
    cloud = np.asarray(pcd.points)
    diag = robust_diagonal(cloud)

    # 3. Planos.
    planes = detect_planes(cloud, diag, settings)
    classify_planes(planes, settings)
    horizontals = sorted((p for p in planes if p.kind == "horizontal"), key=lambda p: p.centroid[1])
    walls = [p for p in planes if p.kind == "vertical"]
    ignored = [p for p in planes if p.kind == "other"]
    median_y = float(np.median(cloud[:, 1]))
    floor = ceiling = None
    if horizontals:
        low, high = horizontals[0], horizontals[-1]
        if low is not high and high.centroid[1] - low.centroid[1] >= settings.min_room_height_ratio * diag:
            floor, ceiling = low, high
        elif low.centroid[1] < median_y:
            floor = low
        else:
            ceiling = low
    if floor is None:
        warnings.append({"code": "NO_FLOOR_DETECTED", "message": "No se detectó el suelo."})
    if ceiling is None:
        warnings.append({"code": "NO_CEILING_DETECTED", "message": "No se detectó el techo."})
    if len(walls) < 3:
        warnings.append({"code": "FEW_WALLS_DETECTED", "message": f"Solo se detectaron {len(walls)} paredes."})
    if ignored:
        warnings.append({"code": "PLANES_IGNORED", "message": f"{len(ignored)} planos inclinados ignorados."})

    floor_y = float(floor.centroid[1]) if floor else float(np.percentile(cloud[:, 1], 1))
    ceiling_y = float(ceiling.centroid[1]) if ceiling else None
    floor_inferred, ceiling_inferred = floor is None, False
    if settings.shell_enabled and ceiling_y is None:
        top = float(np.percentile(cloud[:, 1], settings.ceiling_infer_percentile))
        if top - floor_y >= settings.min_room_height_ratio * diag:
            ceiling_y, ceiling_inferred = top, True
            warnings.append({"code": "CEILING_INFERRED",
                             "message": "No se detectó el techo; se infiere a la altura máxima de la nube."})

    # 4. Paredes: normal hacia el lado de la cámara más cercana (el interior,
    # también en habitaciones cóncavas), ordenadas por orientación.
    floor_ceiling = [p.points for p in (floor, ceiling) if p is not None]
    side_points = np.vstack(floor_ceiling) if floor_ceiling else None
    for wall in walls:
        # Suelo y techo solo existen dentro de la habitación: su lado de la pared es el interior (también
        # en habitaciones cóncavas). Sin votos claros se usa la cámara más cercana.
        vote = _interior_side(wall, side_points, diag, settings)
        if vote is None:
            nearest = cameras[np.argmin(np.linalg.norm(cameras - wall.centroid, axis=1))]
            vote = 1 if wall.normal @ (nearest - wall.centroid) >= 0 else -1
        if vote < 0:
            wall.normal = -wall.normal
    walls.sort(key=lambda w: (np.degrees(np.arctan2(w.normal[2], w.normal[0])) % 360, w.d))
    extents = []
    for wall in walls:
        u = np.cross(_UP, wall.normal)
        lo, hi = np.percentile(wall.points @ u, [settings.plane_extent_percentile,
                                                 100 - settings.plane_extent_percentile])
        extents.append((u, float(lo), float(hi)))

    shell: ShellResult | None = None
    shell_alignment = None
    if settings.shell_enabled:
        lines = [WallLine(np.array([w.normal[0], w.normal[2]]), float(w.d), extents[i][1], extents[i][2],
                          len(w.points), i) for i, w in enumerate(walls)]
        cloud_xz = cloud[:, [0, 2]]
        if room_shape is None:
            lines, alignment = snap_walls_to_axes(lines, settings)
            shell = build_shell(lines, diag, settings, cloud_xz)
        else:
            alignment = None
            shell = build_shell(lines, diag, settings, cloud_xz)
            if shell is not None and room_shape == "rectangular":
                shell, alignment = rectangular_shell(shell, lines, diag, settings, cloud_xz)
        if shell is None:
            warnings.append({"code": "SHELL_NOT_BUILT",
                             "message": f"No se pudo cerrar la habitación: se necesitan al menos "
                                        f"{settings.shell_min_walls} paredes útiles que se puedan unir."})
        else:
            warnings.extend(shell.warnings)
            shell_alignment = alignment
            if alignment and alignment["snapped"]:
                warnings.append({"code": "WALLS_ALIGNED",
                                 "message": f"{len(alignment['snapped'])} pared(es) se enderezaron a los ejes de la "
                                            f"habitación (tolerancia {settings.shell_orthogonalize_deg:g}°): la forma "
                                            "es una versión regularizada de lo observado."})
    if room_shape == "rectangular" and shell_alignment is None:
        warnings.append({"code": "RECTANGULAR_SHAPE_NOT_APPLIED",
                         "message": "No se detectaron cuatro paredes compatibles con un rectángulo; se conservó la forma reconstruida."})
    if shell is not None:
        top_fallback = float(np.percentile(cloud[:, 1], 99))
        built = _shell_surfaces(shell, floor_y, ceiling_y, top_fallback, floor_inferred, ceiling_inferred)
    else:
        built = _legacy_surfaces(walls, extents, floor, ceiling, floor_y, ceiling_y, cloud, diag, settings)
    surfaces, points_out, segments = built["surfaces"], built["measurement_points"], built["segments"]
    wall_lengths, corners, wall_normals = built["wall_lengths"], built["corners"], built["wall_normals"]
    reference, heading = _plan_heading(surfaces, segments) if room_shape else (None, np.eye(3))
    if room_shape and reference is None:
        warnings.append({"code": "PLAN_ORIENTATION_NOT_APPLIED",
                         "message": "No se detectó una pared que permita orientar la planta."})

    # 6. Agrupación de paredes por orientación (módulo 180°).
    groups: list[dict[str, Any]] = []
    for wall_id, normal in wall_normals:
        oriented = heading @ np.array([normal[0], 0.0, normal[1]])
        yaw = float(np.degrees(np.arctan2(oriented[2], oriented[0])) % 180)
        for group in groups:
            delta = abs(yaw - group["yaw_deg"])
            if min(delta, 180 - delta) <= settings.plane_merge_angle_deg:
                group["surface_ids"].append(wall_id)
                break
        else:
            groups.append({"yaw_deg": yaw, "surface_ids": [wall_id]})

    # 7. Recorte a la envolvente de las superficies (descarta atípicos lejanos) y
    # malla (Poisson) sobre la nube orientada hacia el interior. Sin al menos 3
    # paredes la envolvente no es fiable y no se recorta.
    surface_vertices = np.array([v for s in surfaces for v in s["vertices"]])
    if shell is not None or len(walls) >= 3:
        margin = settings.crop_margin_ratio * diag
        keep = np.where(np.all((cloud >= surface_vertices.min(axis=0) - margin)
                               & (cloud <= surface_vertices.max(axis=0) + margin), axis=1))[0]
        pcd = pcd.select_by_index(keep)
        cloud = np.asarray(pcd.points)
        enclosure = surface_vertices
    else:
        enclosure = cloud
    mesh = None
    if settings.geometry_build_mesh if build_mesh is None else build_mesh:
        mesh = _build_mesh(pcd, cameras, diag, settings)

    # 8. Rumbo común a estructura, detalle y mediciones. Después, suelo en y = 0
    # y mínimos de x y z del recinto orientado en 0.
    oriented_enclosure = enclosure @ heading.T if reference else enclosure
    env_min, env_max = oriented_enclosure.min(axis=0), oriented_enclosure.max(axis=0)
    offset = np.array([env_min[0], floor_y, env_min[2]])

    def shift(p) -> list[float]:
        return (heading @ p - offset).tolist()

    for surface in surfaces:
        surface["vertices"] = [shift(v) for v in surface["vertices"]]
        surface["normal"] = (heading @ surface["normal"]).tolist()
    for item in points_out:
        item["position"] = shift(item["position"])
    for seg in segments:
        seg["start"], seg["end"] = shift(seg["start"]), shift(seg["end"])
    if reference:
        pcd.rotate(heading, center=(0, 0, 0))
        if mesh is not None:
            mesh.rotate(heading, center=(0, 0, 0))
    pcd.translate(-offset)
    if mesh is not None:
        mesh.translate(-offset)
    bounds_min, bounds_max = env_min - offset, env_max - offset

    unit = "m" if scale_factor else "arbitrary_unit"
    if not scale_factor:
        warnings.append({"code": "UNSCALED_GEOMETRY",
                         "message": "No hay escala: las unidades son arbitrarias, no metros."})
    spatial = {
        "schema_version": "1.0",
        "coordinate_system": {"name": "scanit-right-handed-y-up", "unit": unit, "origin": "reconstruction_origin",
                              "source_conversion": "arkit_colmap_opencv_open3d_to_scanit"},
        "surfaces": surfaces, "segments": segments, "measurement_points": points_out,
        "bounds": {"min": bounds_min.tolist(), "max": bounds_max.tolist()},
    }
    if room_shape:
        spatial["coordinate_system"]["room_shape"] = room_shape
    if reference:
        spatial["coordinate_system"]["plan_reference_wall_id"] = reference
    dimensions = {
        "unit": unit,
        "room_height": None if ceiling_y is None else float(ceiling_y - floor_y),
        "wall_lengths": wall_lengths,
        "wall_groups": groups,
    }
    quality = {
        "cloud_source": source, "input_points": int(len(points)), "points_after_cleaning": int(len(cloud)),
        "outliers_removed": int(before - after_outliers),
        "robust_diagonal": diag, "gravity_spread": spread,
        "plane_inlier_counts": {"floor": None if floor is None else int(len(floor.points)),
                                "ceiling": None if ceiling is None else int(len(ceiling.points)),
                                "walls": [int(len(w.points)) for w in walls]},
        "corner_count": len(corners),
        "shell": None if shell is None else {
            "walls_detected": sum(1 for e in shell.edges if not e.inferred),
            "walls_inferred": sum(1 for e in shell.edges if e.inferred),
            "walls_merged": len(shell.merged), "walls_not_in_shell": len(shell.unused),
            "floor_inferred": floor_inferred, "ceiling_inferred": ceiling_inferred, "alignment": shell_alignment},
    }
    transform = {"gravity_rotation_colmap_to_scanit": g.tolist(), "scale_factor": factor,
                 "scale_applied": bool(scale_factor), "translation": (-offset).tolist(),
                 "formula": "p_scanit = scale_factor * G @ p_colmap + translation"}
    if reference:
        transform["heading_rotation_scanit"] = heading.tolist()
        transform["formula"] = "p_scanit = scale_factor * H @ G @ p_colmap + translation"
    return GeometryResult(spatial, dimensions, quality, transform, warnings, pcd, mesh)


def _plan_heading(surfaces: list[dict], segments: list[dict]) -> tuple[str | None, np.ndarray]:
    """Rumbo de la base observada más larga, en el cuadrante de +X."""
    observed = {s["id"] for s in surfaces if s["kind"] == "wall" and not s.get("inferred")}
    best_length = 0.0
    reference, rotation = None, np.eye(3)
    for segment in segments:
        if segment["kind"] != "wall_base" or segment["surface_ids"][0] not in observed:
            continue
        delta = np.subtract(segment["end"], segment["start"])
        x, _, z = delta
        length = np.hypot(x, z)
        if length <= best_length:
            continue
        best_length = length
        reference = segment["surface_ids"][0]
        if x < 0 or (x == 0 and z < 0):
            x, z = -x, -z
        cosine, sine = x / length, z / length
        rotation = np.array([[cosine, 0, sine], [0, 1, 0], [-sine, 0, cosine]])
    return reference, rotation


def _interior_side(wall: Plane, side_points: np.ndarray | None, diag: float, settings: Settings) -> int | None:
    """+1 si el interior está del lado de `wall.normal`, -1 si del opuesto y `None` si no hay una mayoría
    clara de puntos de suelo/techo junto a la pared."""
    if side_points is None:
        return None
    u = np.cross(_UP, wall.normal)
    lo, hi = np.percentile(wall.points @ u, [settings.plane_extent_percentile, 100 - settings.plane_extent_percentile])
    along = side_points @ u                       # misma referencia que `lo` y `hi`
    distance = (side_points - wall.centroid) @ wall.normal
    near = (along >= lo) & (along <= hi) & (np.abs(distance) <= settings.shell_side_vote_ratio * diag)
    if int(near.sum()) < settings.shell_side_vote_min_points:
        return None
    positive = float((distance[near] > 0).mean())
    if positive >= settings.shell_side_vote_majority:
        return 1
    if positive <= 1 - settings.shell_side_vote_majority:
        return -1
    return None


def _legacy_surfaces(walls, extents, floor, ceiling, floor_y, ceiling_y, cloud, diag, settings) -> dict[str, Any]:
    """Superficies sin cerrar la habitación (`shell_enabled = False` o paredes insuficientes): cada
    pared mide lo observado y las esquinas son las intersecciones que caen dentro de las extensiones."""
    def wall_point(i: int, u_value: float, y: float) -> list[float]:
        u, _, _ = extents[i]
        c = walls[i].centroid
        p = c + u * (u_value - c @ u)
        return [float(p[0]), y, float(p[2])]

    surfaces: list[dict[str, Any]] = []
    if floor is not None:
        hull = _hull_2d(floor.points[:, [0, 2]])
        surfaces.append({"id": "floor-1", "kind": "floor", "vertices": _vertices_hull(hull, floor_y, True),
                         "normal": [0.0, 1.0, 0.0]})
    if ceiling is not None:
        hull = _hull_2d(ceiling.points[:, [0, 2]])
        surfaces.append({"id": "ceiling-1", "kind": "ceiling", "vertices": _vertices_hull(hull, ceiling_y, False),
                         "normal": [0.0, -1.0, 0.0]})
    for i, wall in enumerate(walls):
        _, lo, hi = extents[i]
        y_bottom = floor_y
        y_top = ceiling_y if ceiling_y is not None else float(np.percentile(wall.points[:, 1], 99))
        surfaces.append({
            "id": f"wall-{i + 1}", "kind": "wall",
            "vertices": [wall_point(i, lo, y_bottom), wall_point(i, hi, y_bottom),
                         wall_point(i, hi, y_top), wall_point(i, lo, y_top)],
            "normal": [float(wall.normal[0]), 0.0, float(wall.normal[2])]})

    # 5. Esquinas: intersección de paredes no paralelas que se tocan.
    tolerance = settings.corner_extent_tolerance_ratio * diag
    sin_min = np.sin(np.radians(settings.corner_min_angle_deg))
    corners: list[dict[str, Any]] = []
    wall_corner_u: dict[int, list[float]] = {i: [] for i in range(len(walls))}
    for i in range(len(walls)):
        for j in range(i + 1, len(walls)):
            a, b = walls[i], walls[j]
            if np.linalg.norm(np.cross(a.normal, b.normal)) < sin_min:
                continue
            xz = np.linalg.solve(np.array([[a.normal[0], a.normal[2]], [b.normal[0], b.normal[2]]]),
                                 np.array([-a.d, -b.d]))
            p = np.array([xz[0], 0.0, xz[1]])
            ua, ub = extents[i][0] @ p, extents[j][0] @ p
            if not (extents[i][1] - tolerance <= ua <= extents[i][2] + tolerance
                    and extents[j][1] - tolerance <= ub <= extents[j][2] + tolerance):
                continue
            wall_corner_u[i].append(float(ua))
            wall_corner_u[j].append(float(ub))
            corners.append({"x": float(xz[0]), "z": float(xz[1]), "walls": [f"wall-{i + 1}", f"wall-{j + 1}"]})

    points_out: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    for n, corner in enumerate(corners, start=1):
        points_out.append({"id": f"corner-{n}-floor", "kind": "corner",
                           "position": [corner["x"], floor_y, corner["z"]], "surface_ids": corner["walls"]})
        if ceiling_y is not None:
            points_out.append({"id": f"corner-{n}-ceiling", "kind": "corner",
                               "position": [corner["x"], ceiling_y, corner["z"]], "surface_ids": corner["walls"]})
            segments.append({"id": f"edge-{n}", "kind": "vertical_edge",
                             "start": [corner["x"], floor_y, corner["z"]],
                             "end": [corner["x"], ceiling_y, corner["z"]], "surface_ids": corner["walls"]})
    wall_lengths = []
    for i in range(len(walls)):
        us = wall_corner_u[i]
        if len(us) >= 2:
            lo_u, hi_u, endpoints = min(us), max(us), "corners"
        else:
            lo_u, hi_u, endpoints = extents[i][1], extents[i][2], "observed_extent"
        segments.append({"id": f"wall-{i + 1}-base", "kind": "wall_base", "surface_ids": [f"wall-{i + 1}"],
                         "start": wall_point(i, lo_u, floor_y), "end": wall_point(i, hi_u, floor_y),
                         "endpoints": endpoints})
        wall_lengths.append({"surface_id": f"wall-{i + 1}", "length": float(hi_u - lo_u), "endpoints": endpoints})
    return {"surfaces": surfaces, "measurement_points": points_out, "segments": segments,
            "wall_lengths": wall_lengths, "corners": corners,
            "wall_normals": [(f"wall-{i + 1}", np.array([w.normal[0], w.normal[2]])) for i, w in enumerate(walls)]}


def _shell_surfaces(shell: ShellResult, floor_y: float, ceiling_y: float | None, top_fallback: float,
                    floor_inferred: bool, ceiling_inferred: bool) -> dict[str, Any]:
    """Superficies de la habitación cerrada: suelo y techo con la forma del polígono y una pared por
    lado. Lo no observado lleva `inferred: true`."""
    vertices, edges = shell.vertices, shell.edges
    count = len(vertices)
    # Mismos identificadores que antes: paredes ordenadas por orientación de su normal.
    order = sorted(range(count), key=lambda e: (float(np.degrees(np.arctan2(edges[e].n[1], edges[e].n[0])) % 360),
                                                edges[e].d))
    ids = {edge: f"wall-{position + 1}" for position, edge in enumerate(order)}
    y_top = ceiling_y if ceiling_y is not None else top_fallback

    def ring(y: float) -> list[list[float]]:
        return [[float(x), y, float(z)] for x, z in vertices]

    surfaces: list[dict[str, Any]] = []
    # El polígono es antihorario en (x, z): como anillo da normal -y (techo); el suelo, invertido.
    floor_surface = {"id": "floor-1", "kind": "floor", "vertices": ring(floor_y)[::-1], "normal": [0.0, 1.0, 0.0]}
    if floor_inferred:
        floor_surface["inferred"] = True
    surfaces.append(floor_surface)
    if ceiling_y is not None:
        ceiling_surface = {"id": "ceiling-1", "kind": "ceiling", "vertices": ring(ceiling_y),
                           "normal": [0.0, -1.0, 0.0]}
        if ceiling_inferred:
            ceiling_surface["inferred"] = True
        surfaces.append(ceiling_surface)

    def approximate(edge: int) -> bool:
        """Longitud aproximada: lado inferido o con un extremo en un lado inferido."""
        return edges[edge].inferred or edges[(edge - 1) % count].inferred or edges[(edge + 1) % count].inferred

    wall_lengths: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    for edge in order:
        a, b = vertices[edge], vertices[(edge + 1) % count]
        wall = {"id": ids[edge], "kind": "wall",
                "vertices": [[float(a[0]), floor_y, float(a[1])], [float(b[0]), floor_y, float(b[1])],
                             [float(b[0]), y_top, float(b[1])], [float(a[0]), y_top, float(a[1])]],
                "normal": [float(edges[edge].n[0]), 0.0, float(edges[edge].n[1])]}
        if edges[edge].inferred:
            wall["inferred"] = True
        surfaces.append(wall)

    corners = [{"x": float(vertices[e][0]), "z": float(vertices[e][1]), "walls": [ids[(e - 1) % count], ids[e]]}
               for e in range(count)]
    points_out: list[dict[str, Any]] = []
    for n, corner in enumerate(corners, start=1):
        points_out.append({"id": f"corner-{n}-floor", "kind": "corner",
                           "position": [corner["x"], floor_y, corner["z"]], "surface_ids": corner["walls"]})
        if ceiling_y is not None:
            points_out.append({"id": f"corner-{n}-ceiling", "kind": "corner",
                               "position": [corner["x"], ceiling_y, corner["z"]], "surface_ids": corner["walls"]})
            segments.append({"id": f"edge-{n}", "kind": "vertical_edge",
                             "start": [corner["x"], floor_y, corner["z"]],
                             "end": [corner["x"], ceiling_y, corner["z"]], "surface_ids": corner["walls"]})
    for edge in order:
        a, b = vertices[edge], vertices[(edge + 1) % count]
        endpoints = "inferred" if approximate(edge) else "corners"
        segments.append({"id": f"{ids[edge]}-base", "kind": "wall_base", "surface_ids": [ids[edge]],
                         "start": [float(a[0]), floor_y, float(a[1])], "end": [float(b[0]), floor_y, float(b[1])],
                         "endpoints": endpoints})
        wall_lengths.append({"surface_id": ids[edge], "length": float(np.linalg.norm(b - a)),
                             "endpoints": endpoints})
    return {"surfaces": surfaces, "measurement_points": points_out, "segments": segments,
            "wall_lengths": wall_lengths, "corners": corners,
            "wall_normals": [(ids[e], edges[e].n) for e in order]}


def _build_mesh(pcd: "o3d.geometry.PointCloud", cameras: np.ndarray, diag: float, settings: Settings):
    pcd = o3d.geometry.PointCloud(pcd)
    pcd.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(
        radius=settings.normal_radius_ratio * diag, max_nn=settings.normal_max_neighbors))
    # Cada normal mira hacia la cámara más cercana a su punto.
    points, normals = np.asarray(pcd.points), np.asarray(pcd.normals).copy()
    for start in range(0, len(points), 20000):
        chunk = points[start:start + 20000]
        nearest = cameras[np.argmin(np.linalg.norm(chunk[:, None, :] - cameras[None], axis=2), axis=1)]
        flip = np.einsum("ij,ij->i", normals[start:start + 20000], nearest - chunk) < 0
        normals[start:start + 20000][flip] *= -1
    pcd.normals = o3d.utility.Vector3dVector(normals)
    try:
        mesh, densities = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(
            pcd, depth=settings.poisson_depth)
    except RuntimeError as exc:
        raise PipelineError("MESH_GENERATION_FAILED", f"Open3D no pudo generar la malla: {exc}") from exc
    densities = np.asarray(densities)
    mesh.remove_vertices_by_mask(densities < np.quantile(densities, settings.poisson_density_trim_quantile))
    mesh.remove_degenerate_triangles()
    mesh.remove_unreferenced_vertices()
    if len(mesh.triangles) == 0:
        raise PipelineError("MESH_GENERATION_FAILED", "La malla generada no tiene triángulos.")
    return mesh
