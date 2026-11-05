"""Detección de marcadores ArUco con OpenCV (solo en el backend) y asociación
de cada observación con su frame y su pose ARKit.

Conversiones de sistemas de coordenadas (documentadas según CLAUDE.md):

* Pose de marcador en OpenCV (`solvePnP`): cámara con x a la derecha, y hacia
  abajo, z hacia delante. El origen del marcador es su centro.
* Cámara ARKit: x a la derecha, y hacia arriba, z hacia atrás (la cámara mira
  a -z). Un punto en cámara OpenCV (x, y, z) es (x, -y, -z) en cámara ARKit.
* `camera_transform` es cámara-a-mundo de ARKit (`values` son las filas de la
  matriz 4x4). El centro del marcador en el mundo ARKit es `M @ [x, -y, -z, 1]`.

Este módulo no produce coordenadas en `scanit-right-handed-y-up`; eso ocurre al
exportar el resultado (Tasks 009/011).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

# Nombres de diccionario admitidos (cv2.aruco). La API solo acepta los de
# `Settings.allowed_aruco_dictionaries`.
_DICTIONARIES = {"DICT_4X4_50": cv2.aruco.DICT_4X4_50}


class ArucoError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass
class Observation:
    frame_id: str
    timestamp: float
    marker_id: int
    corners: list[list[float]]          # 4 esquinas (x, y) en píxeles, orden OpenCV
    reprojection_error_px: float
    marker_pixel_size: float
    camera_position: list[float]        # mundo ARKit
    marker_world_center: list[float]    # mundo ARKit


@dataclass
class FrameDetections:
    observations: list[Observation] = field(default_factory=list)
    unexpected_marker_ids: set[int] = field(default_factory=set)
    ambiguous_ids: set[int] = field(default_factory=set)
    low_quality: int = 0


def get_dictionary(dictionary: str) -> "cv2.aruco.Dictionary":
    if dictionary not in _DICTIONARIES:
        raise ArucoError("UNSUPPORTED_ARUCO_DICTIONARY", f"Diccionario no soportado: {dictionary}")
    return cv2.aruco.getPredefinedDictionary(_DICTIONARIES[dictionary])


def make_detector(dictionary: str) -> "cv2.aruco.ArucoDetector":
    parameters = cv2.aruco.DetectorParameters()
    # Sin refinamiento las esquinas se redondean a píxel enteros y el lado
    # aparente (y con él la distancia estimada) sale sesgado ~1-3 %.
    parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    return cv2.aruco.ArucoDetector(get_dictionary(dictionary), parameters)


def _solve_pose(object_points: np.ndarray, image_points: np.ndarray, k: np.ndarray):
    """Pose del marcador (rvec, tvec, error de reproyección RMS en px).

    Se usa SQPNP y se refina con Levenberg-Marquardt. `SOLVEPNP_IPPE_SQUARE`
    se descartó: con OpenCV 5.0.0 devolvió errores de reproyección de ~40 px
    en vistas fronto-paralelas descentradas, donde ITERATIVE y SQPNP dan ~0."""
    count, rvecs, tvecs, _ = cv2.solvePnPGeneric(object_points, image_points, k, None, flags=cv2.SOLVEPNP_SQPNP)
    best = None
    for i in range(count):
        rvec, tvec = cv2.solvePnPRefineLM(object_points, image_points, k, None, rvecs[i], tvecs[i])
        projected, _ = cv2.projectPoints(object_points, rvec, tvec, k, None)
        error = float(np.sqrt(np.mean(np.sum((projected.reshape(4, 2) - image_points) ** 2, axis=1))))
        if best is None or error < best[2]:
            best = (rvec, tvec, error)
    return best


def detect_frame(
    detector: "cv2.aruco.ArucoDetector",
    image_path: Path,
    frame: dict[str, Any],
    expected_ids: set[int],
    marker_side_m: float,
    min_marker_pixels: float,
    max_reprojection_error_px: float,
) -> FrameDetections:
    """Detecta marcadores en un frame. `frame` es el metadato guardado
    (`FrameMetadata` en JSON). Los marcadores repetidos en el mismo frame se
    descartan por ambiguos; los de baja calidad se cuentan, no se usan."""
    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ArucoError("FRAME_IMAGE_UNREADABLE", f"No se pudo leer la imagen del frame '{frame['frame_id']}'.")
    corners_list, ids, _ = detector.detectMarkers(image)
    out = FrameDetections()
    if ids is None:
        return out

    ids_flat = [int(i) for i in ids.ravel()]
    k = np.array(frame["intrinsics"]["values"], dtype=np.float64)
    pose = np.array(frame["camera_transform"]["values"], dtype=np.float64)
    half = marker_side_m / 2
    object_points = np.array([[-half, half, 0], [half, half, 0], [half, -half, 0], [-half, -half, 0]],
                             dtype=np.float64)

    for marker_id, corners in zip(ids_flat, corners_list):
        if marker_id not in expected_ids:
            out.unexpected_marker_ids.add(marker_id)
            continue
        if ids_flat.count(marker_id) > 1:
            out.ambiguous_ids.add(marker_id)
            continue
        pts = corners.reshape(4, 2).astype(np.float64)
        side_px = float(np.mean([np.linalg.norm(pts[i] - pts[(i + 1) % 4]) for i in range(4)]))
        solution = _solve_pose(object_points, pts, k)
        if solution is None:
            out.low_quality += 1
            continue
        rvec, tvec, error = solution
        if side_px < min_marker_pixels or error > max_reprojection_error_px or tvec[2, 0] <= 0:
            out.low_quality += 1
            continue
        x, y, z = (float(v) for v in tvec.ravel())
        world = pose @ np.array([x, -y, -z, 1.0])
        out.observations.append(Observation(
            frame_id=frame["frame_id"],
            timestamp=float(frame["timestamp"]),
            marker_id=marker_id,
            corners=pts.tolist(),
            reprojection_error_px=error,
            marker_pixel_size=side_px,
            camera_position=pose[:3, 3].tolist(),
            marker_world_center=world[:3].tolist(),
        ))
    return out
