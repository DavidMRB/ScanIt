"""Estimación de escala por escaneo con la referencia ArUco (Task 006c).

La escala pertenece a **un** escaneo: se calcula con marcadores detectados en
las imágenes de ese mismo escaneo y nunca se reutiliza desde otro. Sin
referencia válida el resultado es `unscaled`; no se inventa un factor.

Método
------
1. Se detectan los dos marcadores requeridos (`marker_ids[:2]` de la board) en
   las imágenes que COLMAP registró (`poses.json`).
2. Las 4 esquinas de cada marcador se triangulan (DLT) con las poses de COLMAP
   y la cámara PINHOLE de COLMAP. El resultado está en unidades arbitrarias de
   COLMAP. Las vistas con error de reproyección alto se descartan una a una.
3. `scale_factor` = distancia real entre centros / distancia entre centros en
   COLMAP. Multiplicar por él las coordenadas de COLMAP da metros.
4. Comprobación cruzada: el lado impreso real dividido por el lado triangulado
   da una segunda escala por marcador; debe coincidir con la anterior.

Sistemas de coordenadas: `poses.json` guarda poses COLMAP mundo-a-cámara con
ejes de cámara OpenCV (x derecha, y abajo, z delante) y cuaternión (w, x, y,
z). Las esquinas en píxeles de `aruco.py` ya están en esa convención de imagen.
Este módulo no convierte a `scanit-right-handed-y-up` (Task 009); solo estima
el factor de escala.

Estados (decisión del usuario, umbrales provisionales en `config.py`):

* marcadores no trianguables → `UNCALIBRATED`, `unscaled`;
* escala calculable pero con criterios de validación sin cumplir →
  `REFERENCE_DETECTED`, `aruco_scan` (aproximada);
* todo consistente → `VALIDATED`, `aruco_scan`;
* discrepancia grave entre las estimaciones de escala → `INVALID`, `unscaled`.
"""

from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from . import aruco
from .config import Settings
from .statuses import CalibrationStatus, ScaleSource, derive_metric_status


def quaternion_to_rotation(q_wxyz: list[float]) -> np.ndarray:
    q = np.asarray(q_wxyz, dtype=np.float64)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _triangulate_point(rts: list[tuple[np.ndarray, np.ndarray]], normalized: np.ndarray) -> np.ndarray | None:
    """DLT en coordenadas normalizadas. `normalized` es (n, 2)."""
    rows = []
    for (rotation, translation), (x, y) in zip(rts, normalized):
        p = np.hstack([rotation, translation.reshape(3, 1)])
        rows.append(x * p[2] - p[0])
        rows.append(y * p[2] - p[1])
    _, _, vt = np.linalg.svd(np.array(rows))
    homogeneous = vt[-1]
    if abs(homogeneous[3]) < 1e-12:
        return None
    return homogeneous[:3] / homogeneous[3]


def _project(rotation: np.ndarray, translation: np.ndarray, k: np.ndarray, point: np.ndarray):
    camera = rotation @ point + translation
    if camera[2] <= 0:
        return None
    return np.array([k[0] * camera[0] / camera[2] + k[2], k[1] * camera[1] / camera[2] + k[3]])


def triangulate_marker(views: list[dict[str, Any]], camera_params: list[float],
                       max_reprojection_px: float) -> dict[str, Any] | None:
    """Triangula las 4 esquinas con todas las vistas y descarta de a una la de
    peor error mientras supere el umbral y queden más de dos. `None` si no hay
    solución con al menos dos vistas con los puntos delante de la cámara."""
    fx, fy, cx, cy = camera_params
    views = list(views)
    dropped: list[str] = []
    while len(views) >= 2:
        rts = [(v["rotation"], v["translation"]) for v in views]
        corners3d = []
        for corner in range(4):
            pixels = np.array([v["corners"][corner] for v in views])
            normalized = np.column_stack([(pixels[:, 0] - cx) / fx, (pixels[:, 1] - cy) / fy])
            point = _triangulate_point(rts, normalized)
            if point is None:
                return None
            corners3d.append(point)
        errors = []
        for v in views:
            squared = []
            for corner, point in enumerate(corners3d):
                projected = _project(v["rotation"], v["translation"], camera_params, point)
                squared.append(np.inf if projected is None
                               else float(np.sum((projected - np.array(v["corners"][corner])) ** 2)))
            errors.append(float(np.sqrt(np.mean(squared))))
        worst = int(np.argmax(errors))
        if errors[worst] > max_reprojection_px and len(views) > 2:
            dropped.append(views.pop(worst)["frame_id"])
            continue
        if not np.isfinite(errors[worst]):
            return None
        pts = np.array(corners3d)
        center = pts.mean(axis=0)
        centers_cam = [-v["rotation"].T @ v["translation"] for v in views]
        rays = np.array([center - c for c in centers_cam])
        rays /= np.linalg.norm(rays, axis=1, keepdims=True)
        angle = max(float(np.degrees(np.arccos(np.clip(a @ b, -1.0, 1.0)))) for a, b in combinations(rays, 2))
        side = float(np.mean([np.linalg.norm(pts[i] - pts[(i + 1) % 4]) for i in range(4)]))
        return {
            "center": center, "side": side, "frame_ids": [v["frame_id"] for v in views],
            "dropped_frame_ids": dropped, "reprojection_rms_px": float(np.sqrt(np.mean(np.square(errors)))),
            "max_reprojection_px": errors[worst], "triangulation_angle_deg": angle,
        }
    return None


def cap_after_failed_precheck(result: dict[str, Any]) -> dict[str, Any]:
    """Si el usuario continuó tras una comprobación previa insuficiente (app iOS,
    Task 006d), la escala nunca queda `VALIDATED`: se rebaja a
    `REFERENCE_DETECTED` (aproximada) con un motivo explícito. Los demás estados
    no cambian."""
    if result["calibration_status"] != CalibrationStatus.VALIDATED.value:
        return result
    source, status = ScaleSource(result["scale_source"]), CalibrationStatus.REFERENCE_DETECTED
    result = dict(result)
    result.update(calibration_status=status.value, metric_status=derive_metric_status(source, status).value,
                  reasons=[*result["reasons"], _reason(
                      "PRECHECK_INSUFFICIENT",
                      "La comprobación previa de la referencia fue insuficiente y se continuó igualmente; "
                      "la escala no se considera validada.")])
    return result


def unscaled_result(scan_id: str, calibration_status: CalibrationStatus,
                    reasons: list[dict[str, Any]]) -> dict[str, Any]:
    return _result(scan_id, ScaleSource.UNSCALED, calibration_status, None, reasons, [], None, None)


def _result(scan_id: str, source: ScaleSource, calibration: CalibrationStatus, factor: float | None,
            reasons: list[dict[str, Any]], markers: list[dict[str, Any]], separation: dict[str, Any] | None,
            board_id: str | None, **extra: Any) -> dict[str, Any]:
    return {
        "scan_id": scan_id,
        "scale_source": source.value,
        "calibration_status": calibration.value,
        "metric_status": derive_metric_status(source, calibration).value,
        "scale_factor": factor,   # metros por unidad de COLMAP; `None` si no hay escala
        "scale_unit": "m_per_colmap_unit",
        "board_id": board_id,
        "reasons": reasons,
        "markers": markers,
        "separation": separation,
        **extra,
    }


def _reason(code: str, message: str, marker_id: int | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "marker_id": marker_id}


def estimate_scale(scan_id: str, reference: dict[str, Any], poses: dict[str, Any],
                   frames: list[dict[str, Any]], images_dir: Path, settings: Settings) -> dict[str, Any]:
    """Estima y valida la escala de un escaneo. Lanza `aruco.ArucoError` si una
    imagen registrada no se puede leer (error explícito, no se omite)."""
    board, dims = reference["board"], reference["known_dimensions"]
    required: list[int] = board["marker_ids"][:2]
    side_m, separation_m = dims["printed_marker_side_m"], dims["marker_separation_m"]
    camera_params = poses["camera_params"]

    frames_by_id = {f["frame_id"]: f for f in frames}
    detector = aruco.make_detector(board["dictionary"])
    views: dict[int, list[dict[str, Any]]] = {i: [] for i in required}
    registered = [im for im in poses["images"] if im["frame_id"] in frames_by_id]
    frames_with_detections = 0
    for image in registered:
        found = aruco.detect_frame(
            detector, images_dir / f"{image['frame_id']}.jpg", frames_by_id[image["frame_id"]], set(required),
            side_m, settings.min_marker_pixels, settings.max_reprojection_error_px)
        if found.observations:
            frames_with_detections += 1
        rotation = quaternion_to_rotation(image["qvec_wxyz"])
        translation = np.array(image["tvec"], dtype=np.float64)
        for o in found.observations:
            views[o.marker_id].append({"frame_id": o.frame_id, "corners": o.corners,
                                       "rotation": rotation, "translation": translation})

    reasons: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    solved: dict[int, dict[str, Any]] = {}
    for marker_id in required:
        entry: dict[str, Any] = {"marker_id": marker_id, "candidate_frames": len(views[marker_id]),
                                 "frame_count": 0, "triangulation_angle_deg": None,
                                 "reprojection_rms_px": None, "side_colmap_units": None,
                                 "scale_from_side": None}
        markers.append(entry)
        if not views[marker_id]:
            reasons.append(_reason("MARKER_NOT_DETECTED", f"El marcador {marker_id} no se detectó en ninguna "
                                   "imagen registrada por COLMAP.", marker_id))
            continue
        tri = triangulate_marker(views[marker_id], camera_params, settings.scale_max_reprojection_px)
        if tri is None:
            reasons.append(_reason("MARKER_NOT_TRIANGULABLE", f"El marcador {marker_id} no se pudo triangular "
                                   f"(vistas candidatas: {len(views[marker_id])}, mínimo 2 utilizables).", marker_id))
            continue
        solved[marker_id] = tri
        entry.update(frame_count=len(tri["frame_ids"]), dropped_frame_ids=tri["dropped_frame_ids"],
                     triangulation_angle_deg=tri["triangulation_angle_deg"],
                     reprojection_rms_px=tri["reprojection_rms_px"], side_colmap_units=tri["side"],
                     scale_from_side=side_m / tri["side"] if tri["side"] > 0 else None)

    if len(solved) < len(required):
        return _result(scan_id, ScaleSource.UNSCALED, CalibrationStatus.UNCALIBRATED, None, reasons, markers,
                       None, board["board_id"], frames_considered=len(registered),
                       frames_with_detections=frames_with_detections)

    a, b = (solved[i]["center"] for i in required)
    distance = float(np.linalg.norm(a - b))
    if distance <= 0:
        reasons.append(_reason("DEGENERATE_SEPARATION", "Los dos marcadores triangulan al mismo punto."))
        return _result(scan_id, ScaleSource.UNSCALED, CalibrationStatus.UNCALIBRATED, None, reasons, markers,
                       None, board["board_id"], frames_considered=len(registered),
                       frames_with_detections=frames_with_detections)

    factor = separation_m / distance
    differences = []
    for entry in markers:
        side_scale = entry["scale_from_side"]
        entry["relative_difference_to_separation_scale"] = abs(side_scale / factor - 1) if side_scale else None
        if entry["relative_difference_to_separation_scale"] is not None:
            differences.append(entry["relative_difference_to_separation_scale"])
    worst = max(differences) if differences else float("inf")
    separation = {"known_separation_m": separation_m, "colmap_separation": distance,
                  "max_relative_difference": worst}

    # Criterios de validación (soft): no impiden aplicar la escala, pero la dejan aproximada.
    for entry in markers:
        mid = entry["marker_id"]
        if entry["frame_count"] < settings.min_frames_per_marker:
            reasons.append(_reason("MARKER_TOO_FEW_FRAMES", f"El marcador {mid} se usó en {entry['frame_count']} "
                                   f"frames (mínimo {settings.min_frames_per_marker}).", mid))
        if entry["triangulation_angle_deg"] < settings.scale_min_triangulation_angle_deg:
            reasons.append(_reason("INSUFFICIENT_TRIANGULATION_ANGLE", f"El marcador {mid} se triangula con "
                                   f"{entry['triangulation_angle_deg']:.1f}° (mínimo "
                                   f"{settings.scale_min_triangulation_angle_deg}°).", mid))
        if entry["reprojection_rms_px"] > settings.scale_max_reprojection_px:
            reasons.append(_reason("HIGH_REPROJECTION_ERROR", f"El marcador {mid} tiene un error de reproyección "
                                   f"de {entry['reprojection_rms_px']:.2f} px.", mid))
    if worst > settings.scale_max_relative_difference:
        reasons.append(_reason("SCALE_ESTIMATES_DISAGREE", "La escala por separación y la escala por lado del "
                               f"marcador difieren un {worst:.0%} (máximo {settings.scale_max_relative_difference:.0%})."))

    extra = {"frames_considered": len(registered), "frames_with_detections": frames_with_detections}
    if worst > settings.scale_invalid_relative_difference:
        reasons.append(_reason("SCALE_INCONSISTENT", "Las estimaciones de escala son incompatibles "
                               f"({worst:.0%}); la referencia o sus dimensiones registradas no son fiables."))
        return _result(scan_id, ScaleSource.UNSCALED, CalibrationStatus.INVALID, None, reasons, markers,
                       separation, board["board_id"], candidate_scale_factor=factor, **extra)
    status = CalibrationStatus.REFERENCE_DETECTED if reasons else CalibrationStatus.VALIDATED
    return _result(scan_id, ScaleSource.ARUCO_SCAN, status, factor, reasons, markers, separation,
                   board["board_id"], **extra)
