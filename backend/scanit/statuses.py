"""Enumeraciones de estado. `calibration_status` y `processing_status` son
independientes (spec 04); `publication_status` registra la subida al almacenamiento (R2)."""

from __future__ import annotations

from enum import Enum


class CaptureMethod(str, Enum):
    PHOTOGRAMMETRY = "photogrammetry"


class ScaleSource(str, Enum):
    ARUCO_SCAN = "aruco_scan"
    ARKIT_ESTIMATED = "arkit_estimated"
    UNSCALED = "unscaled"


class CalibrationStatus(str, Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING_REFERENCE = "PENDING_REFERENCE"
    REFERENCE_DETECTED = "REFERENCE_DETECTED"
    VALIDATED = "VALIDATED"
    UNCALIBRATED = "UNCALIBRATED"
    INVALID = "INVALID"


class ProcessingStatus(str, Enum):
    QUEUED = "QUEUED"
    RECONSTRUCTING = "RECONSTRUCTING"
    SCALING = "SCALING"
    MEASURING = "MEASURING"
    CONVERTING = "CONVERTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


ACTIVE_PROCESSING_STATUSES = (
    ProcessingStatus.QUEUED,
    ProcessingStatus.RECONSTRUCTING,
    ProcessingStatus.SCALING,
    ProcessingStatus.MEASURING,
    ProcessingStatus.CONVERTING,
)


class PublicationStatus(str, Enum):
    # El contrato solo fija `PUBLISHED`; la Task 012 puede ampliar este conjunto.
    NOT_PUBLISHED = "NOT_PUBLISHED"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


class MetricStatus(str, Enum):
    VALIDATED = "validated"
    APPROXIMATE = "approximate"
    UNSCALED = "unscaled"


class ReferenceDecision(str, Enum):
    USE_REFERENCE = "use_reference"
    DEFER_REFERENCE = "defer_reference"


def derive_metric_status(scale_source: ScaleSource, calibration_status: CalibrationStatus) -> MetricStatus:
    """Tabla de docs/contracts/storage-and-result.md. `INVALID` siempre da
    `unscaled`; las combinaciones no listadas se tratan como `unscaled`, nunca
    como `validated`."""
    if calibration_status == CalibrationStatus.INVALID:
        return MetricStatus.UNSCALED
    if scale_source == ScaleSource.ARUCO_SCAN:
        if calibration_status == CalibrationStatus.VALIDATED:
            return MetricStatus.VALIDATED
        if calibration_status == CalibrationStatus.REFERENCE_DETECTED:
            return MetricStatus.APPROXIMATE
    if scale_source == ScaleSource.ARKIT_ESTIMATED and calibration_status == CalibrationStatus.UNCALIBRATED:
        return MetricStatus.APPROXIMATE
    return MetricStatus.UNSCALED
