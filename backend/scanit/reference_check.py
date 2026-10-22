"""Evaluación de la comprobación previa de la referencia (Task 006b).

Criterio de MVP (decisión del usuario): al menos 2 marcadores ArUco válidos
del diccionario configurado, con IDs distintos, observados en varios frames
del recorrido con detección consistente, y con evidencia de una escala
estable. No se fijan umbrales de cobertura porcentual ni de precisión final;
los umbrales usados son criterios provisionales y configurables.

La escala definitiva se estima en la Task 006c. Aquí solo se comprueba que la
referencia *permitiría* una escala estable: la posición de cada marcador (por
PnP con el lado impreso real y la pose ARKit) debe ser consistente entre
observaciones, y la distancia entre los dos marcadores debe coincidir con la
registrada por el usuario.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .aruco import Observation
from .config import Settings


def _max_pairwise_angle_deg(observations: list[Observation]) -> float:
    """Mayor ángulo entre las direcciones cámara→marcador (mundo) de las
    observaciones: mide cuánto cambió el punto de vista."""
    vectors = np.array([np.array(o.marker_world_center) - np.array(o.camera_position) for o in observations])
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = vectors / np.where(norms == 0, 1, norms)
    cosines = np.clip(unit @ unit.T, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosines.min())))


def evaluate(
    observations: list[Observation],
    required_ids: list[int],
    known_separation_m: float,
    frames_checked: int,
    ignored: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    """Devuelve `sufficient`, la evidencia por marcador y las razones
    explícitas cuando no es suficiente. Nunca inventa una escala."""
    reasons: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    centers: dict[int, np.ndarray] = {}

    if frames_checked == 0:
        reasons.append({"code": "NO_FRAMES", "message": "No hay frames que comprobar.", "marker_id": None})

    for marker_id in required_ids:
        obs = [o for o in observations if o.marker_id == marker_id]
        frame_count = len({o.frame_id for o in obs})
        entry: dict[str, Any] = {
            "marker_id": marker_id,
            "observation_count": len(obs),
            "frame_count": frame_count,
            "view_angle_spread_deg": None,
            "position_rms_m": None,
        }
        if frame_count == 0:
            reasons.append({"code": "MARKER_NOT_DETECTED",
                            "message": f"El marcador {marker_id} no se detectó con calidad suficiente.",
                            "marker_id": marker_id})
        else:
            points = np.array([o.marker_world_center for o in obs])
            median = np.median(points, axis=0)
            centers[marker_id] = median
            entry["position_rms_m"] = float(np.sqrt(np.mean(np.sum((points - median) ** 2, axis=1))))
            entry["view_angle_spread_deg"] = _max_pairwise_angle_deg(obs) if len(obs) > 1 else 0.0
            if frame_count < settings.min_frames_per_marker:
                reasons.append({"code": "MARKER_TOO_FEW_FRAMES",
                                "message": f"El marcador {marker_id} aparece en {frame_count} frames "
                                           f"(mínimo {settings.min_frames_per_marker}).",
                                "marker_id": marker_id})
            if entry["view_angle_spread_deg"] < settings.min_view_angle_spread_deg:
                reasons.append({"code": "INSUFFICIENT_VIEW_ANGLES",
                                "message": f"El marcador {marker_id} se vio desde puntos de vista demasiado "
                                           f"parecidos ({entry['view_angle_spread_deg']:.1f}°).",
                                "marker_id": marker_id})
            if entry["position_rms_m"] > settings.max_marker_position_rms_m:
                reasons.append({"code": "INCONSISTENT_MARKER_POSITION",
                                "message": f"La posición del marcador {marker_id} varía demasiado entre "
                                           f"observaciones ({entry['position_rms_m']:.3f} m).",
                                "marker_id": marker_id})
        markers.append(entry)

    scale_evidence: dict[str, Any] = {
        "known_separation_m": known_separation_m,
        "estimated_separation_m": None,
        "relative_difference": None,
        "consistent": None,
    }
    if len(centers) == len(required_ids) and len(required_ids) >= 2:
        a, b = (centers[i] for i in required_ids[:2])
        estimated = float(np.linalg.norm(a - b))
        difference = abs(estimated - known_separation_m) / known_separation_m
        scale_evidence.update(estimated_separation_m=estimated, relative_difference=difference,
                              consistent=difference <= settings.max_separation_relative_difference)
        if not scale_evidence["consistent"]:
            reasons.append({"code": "INCONSISTENT_SEPARATION",
                            "message": f"La distancia estimada entre marcadores ({estimated:.3f} m) no coincide "
                                       f"con la registrada ({known_separation_m:.3f} m).",
                            "marker_id": None})

    return {
        "sufficient": not reasons,
        "frames_checked": frames_checked,
        "frames_with_detections": len({o.frame_id for o in observations}),
        "markers": markers,
        "scale_evidence": scale_evidence,
        "reasons": reasons,
        "ignored": ignored,
    }
