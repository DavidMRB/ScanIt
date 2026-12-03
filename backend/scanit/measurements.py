"""Capa de mediciones y error (Task 010).

Independiente del método de reconstrucción: consume un `spatial_result`
(`docs/contracts/spatial-result.md`) y el estado de escala del escaneo. Las
mediciones se conservan siempre, también las aproximadas y las sin escala, con
su unidad y su `metric_status`; nunca se descartan por no estar validadas.

Unidad: `value` está en la unidad de `coordinate_system.unit`. `value_m` solo
existe (y el error solo se calcula) cuando esa unidad es `"m"`, es decir, con
escala métrica aplicada (`validated` o `approximate`). Con `arbitrary_unit`,
`value_m` es `None` y el error no es calculable.

Fórmulas (spec 06):

    E_abs = |M_scan - M_real|
    E_%   = |M_scan - M_real| / M_real × 100

`M_real` se registra con `POST /scans/{id}/measurement-references` y se asocia a
la medición por `measurement_id`. El error se calcula al leer, con la última
referencia registrada para cada medición, de modo que se puede registrar
`m_real` antes o después de generar la medición.

Identificadores de medición (estables entre reprocesados):

* `wall-N-length`: longitud de la pared `wall-N` (segmento `wall-N-base`);
* `room-height`: distancia vertical entre el suelo y el techo;
* `diagonal-corner-A-corner-B`: diagonales de suelo cuando hay exactamente 4
  esquinas (solo entre esquinas que no comparten pared);
* `distance-<punto_a>-<punto_b>`: distancia entre dos `measurement_points`
  elegidos (`measure_between`).

Confianza (escala definida por ScanIt, sin número arbitrario): `high`, `medium`
o `low`, el mínimo entre la que da el estado métrico (`validated` → high,
`approximate` → medium, `unscaled` → low) y la que da la geometría (extremos en
esquinas → high; extensión observada → low).
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

import numpy as np

from .statuses import CalibrationStatus, MetricStatus, ScaleSource, derive_metric_status

_LEVELS = ("low", "medium", "high")
_METRIC_LEVEL = {MetricStatus.VALIDATED: "high", MetricStatus.APPROXIMATE: "medium", MetricStatus.UNSCALED: "low"}


class MeasurementError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def absolute_error(m_scan: float, m_real: float) -> float:
    return abs(m_scan - m_real)


def relative_error_percent(m_scan: float, m_real: float) -> float:
    if m_real <= 0:
        raise MeasurementError("INVALID_M_REAL", "m_real debe ser mayor que 0.")
    return abs(m_scan - m_real) / m_real * 100


def _scale_warnings(metric_status: MetricStatus, calibration_status: CalibrationStatus) -> list[dict[str, str]]:
    if calibration_status == CalibrationStatus.INVALID:
        return [{"code": "REFERENCE_INVALID",
                 "message": "La referencia ArUco se declaró inválida; la medida no tiene escala."}]
    if metric_status == MetricStatus.UNSCALED:
        return [{"code": "NO_METRIC_SCALE", "message": "Sin escala métrica: la medida está en unidades arbitrarias."}]
    if metric_status == MetricStatus.APPROXIMATE:
        return [{"code": "APPROXIMATE_SCALE",
                 "message": "Escala aproximada: la referencia no cumplió todos los criterios de validación."}]
    return []


class _Context:
    def __init__(self, spatial: dict[str, Any], scale_source: ScaleSource, calibration: CalibrationStatus):
        self.spatial = spatial
        self.unit = spatial["coordinate_system"]["unit"]
        self.scale_source = scale_source
        self.calibration = calibration
        self.metric_status = derive_metric_status(scale_source, calibration)
        # Una unidad métrica sin estado métrico coherente indicaría un error de la etapa anterior.
        if (self.unit == "m") != (self.metric_status != MetricStatus.UNSCALED):
            raise MeasurementError(
                "INCONSISTENT_UNIT_AND_SCALE",
                f"La unidad '{self.unit}' no es coherente con scale_source={scale_source.value} y "
                f"calibration_status={calibration.value}.")

    def build(self, measurement_id: str, kind: str, label: str, value: float, geometry_level: str,
              extra: dict[str, Any], reasons: list[str] | None = None) -> dict[str, Any]:
        level = min(_LEVELS.index(_METRIC_LEVEL[self.metric_status]), _LEVELS.index(geometry_level))
        confidence_reasons = list(reasons or [])
        if self.metric_status != MetricStatus.VALIDATED:
            confidence_reasons.append(f"metric_status={self.metric_status.value}")
        return {
            "measurement_id": measurement_id, "type": kind, "label": label,
            "value": float(value), "unit": self.unit,
            "value_m": float(value) if self.unit == "m" else None,
            "source": "photogrammetry", "scale_source": self.scale_source.value,
            "calibration_status": self.calibration.value, "metric_status": self.metric_status.value,
            "confidence": _LEVELS[level], "confidence_reasons": confidence_reasons,
            "warnings": _scale_warnings(self.metric_status, self.calibration),
            **extra,
        }


def _distance(a: list[float], b: list[float]) -> float:
    return float(np.linalg.norm(np.array(a) - np.array(b)))


def build_measurements(spatial_result: dict[str, Any], scale_source: ScaleSource,
                       calibration_status: CalibrationStatus) -> list[dict[str, Any]]:
    """Mediciones automáticas: paredes, altura y diagonales."""
    ctx = _Context(spatial_result, scale_source, calibration_status)
    out: list[dict[str, Any]] = []

    for seg in spatial_result["segments"]:
        if seg["kind"] != "wall_base":
            continue
        wall = seg["surface_ids"][0]
        endpoints = seg.get("endpoints")
        observed = endpoints in ("observed_extent", "inferred")
        out.append(ctx.build(
            f"{wall}-length", "length", f"Longitud de {wall}", _distance(seg["start"], seg["end"]),
            "low" if observed else "high",
            {"points": {"start": seg["start"], "end": seg["end"]}, "surface_ids": [wall], "segment_id": seg["id"]},
            [f"endpoints={endpoints}: " + ("la pared no tiene dos esquinas detectadas" if endpoints == "observed_extent"
                                          else "la pared o una esquina vecina se infirió al cerrar la habitación")]
            if observed else None))

    surfaces = {s["id"]: s for s in spatial_result["surfaces"]}
    if "floor-1" in surfaces and "ceiling-1" in surfaces:
        floor_y = surfaces["floor-1"]["vertices"][0][1]
        ceiling_y = surfaces["ceiling-1"]["vertices"][0][1]
        inferred = [i for i in ("floor-1", "ceiling-1") if surfaces[i].get("inferred")]
        out.append(ctx.build("room-height", "height", "Altura (suelo a techo)", abs(ceiling_y - floor_y),
                             "low" if inferred else "high",
                             {"points": None, "surface_ids": ["floor-1", "ceiling-1"]},
                             [f"{', '.join(inferred)} se infirió: la altura es aproximada"] if inferred else None))

    corners = [p for p in spatial_result["measurement_points"] if p["id"].endswith("-floor")]
    if len(corners) == 4:
        for a, b in combinations(corners, 2):
            if set(a["surface_ids"]) & set(b["surface_ids"]):
                continue
            na, nb = a["id"].removesuffix("-floor"), b["id"].removesuffix("-floor")
            out.append(ctx.build(f"diagonal-{na}-{nb}", "diagonal", f"Diagonal {na} - {nb}",
                                 _distance(a["position"], b["position"]), "high",
                                 {"points": {"start": a["position"], "end": b["position"]},
                                  "surface_ids": sorted(set(a["surface_ids"]) | set(b["surface_ids"]))}))
    return out


def measure_between(spatial_result: dict[str, Any], point_a: str, point_b: str, scale_source: ScaleSource,
                    calibration_status: CalibrationStatus) -> dict[str, Any]:
    """Distancia entre dos `measurement_points` elegidos por el usuario."""
    points = {p["id"]: p for p in spatial_result["measurement_points"]}
    missing = [i for i in (point_a, point_b) if i not in points]
    if missing:
        raise MeasurementError("UNKNOWN_MEASUREMENT_POINT", f"Puntos de medición inexistentes: {', '.join(missing)}.")
    if point_a == point_b:
        raise MeasurementError("DEGENERATE_MEASUREMENT", "Los dos puntos son el mismo.")
    ctx = _Context(spatial_result, scale_source, calibration_status)
    a, b = points[point_a]["position"], points[point_b]["position"]
    return ctx.build(f"distance-{point_a}-{point_b}", "distance", f"Distancia {point_a} - {point_b}",
                     _distance(a, b), "high", {"points": {"start": a, "end": b}, "surface_ids": []})


def apply_references(measurements: list[dict[str, Any]], references: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Asocia a cada medición su `m_real` más reciente (`references` ordenadas
    por fecha de registro) y calcula el error si hay escala métrica."""
    latest = {r["measurement_id"]: r for r in references}
    out = []
    for m in measurements:
        m = dict(m)
        ref = latest.get(m["measurement_id"])
        m.update(m_real=None, reference_id=None, absolute_error_m=None, relative_error_percent=None,
                 error_status="no_reference")
        if ref is not None:
            m.update(m_real=ref["m_real"], reference_id=ref["reference_id"])
            if m["value_m"] is None:
                m["error_status"] = "not_computable_no_metric_scale"
            else:
                m["absolute_error_m"] = absolute_error(m["value_m"], ref["m_real"])
                m["relative_error_percent"] = relative_error_percent(m["value_m"], ref["m_real"])
                m["error_status"] = "computed"
        out.append(m)
    return out
