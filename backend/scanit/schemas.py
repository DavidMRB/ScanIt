"""Modelos Pydantic de la API (snake_case). El OpenAPI generado es la fuente
ejecutable de tipos y validaciones (docs/contracts/api.md)."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .statuses import (
    CalibrationStatus,
    CaptureMethod,
    MetricStatus,
    ProcessingStatus,
    PublicationStatus,
    ReferenceDecision,
    ScaleSource,
)

Finite = Annotated[float, Field(allow_inf_nan=False)]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
FRAME_FILE_RE = re.compile(r"^frames/([A-Za-z0-9_-]{1,64})\.jpg$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Scans -----------------------------------------------------------------

class ScanCreate(Strict):
    device_model: str = Field(min_length=1, max_length=64)
    ios_version: str = Field(min_length=1, max_length=32)
    capture_method: CaptureMethod = CaptureMethod.PHOTOGRAMMETRY
    deletion_public_key: str | None = Field(default=None, min_length=44, max_length=44)


class PublicationDeleteProof(Strict):
    request_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    issued_at: int = Field(ge=0)
    signature: str = Field(min_length=88, max_length=88)


class BoardDefinition(Strict):
    board_id: Identifier
    marker_type: Literal["aruco"]
    dictionary: str
    marker_ids: list[int] = Field(min_length=2, max_length=50)

    @model_validator(mode="after")
    def _unique_ids(self) -> "BoardDefinition":
        if len(set(self.marker_ids)) != len(self.marker_ids) or any(i < 0 for i in self.marker_ids):
            raise ValueError("marker_ids debe contener enteros >= 0 sin repetir")
        return self


class KnownDimensions(Strict):
    printed_marker_side_m: Finite = Field(gt=0)
    marker_separation_m: Finite = Field(gt=0)


class MetricReferenceRequest(Strict):
    decision: ReferenceDecision
    board: BoardDefinition | None = None
    known_dimensions: KnownDimensions | None = None


class MetricReferenceState(Strict):
    decision: ReferenceDecision
    board: BoardDefinition | None = None
    known_dimensions: KnownDimensions | None = None


class JobSummary(Strict):
    job_id: str
    processing_status: ProcessingStatus


class ScanResponse(Strict):
    scan_id: str
    created_at: str
    device_model: str
    ios_version: str
    capture_method: CaptureMethod
    scale_source: ScaleSource
    calibration_status: CalibrationStatus
    # Estado del último job; `None` si todavía no hay ninguno.
    processing_status: ProcessingStatus | None
    publication_status: PublicationStatus
    metric_status: MetricStatus
    metric_reference: MetricReferenceState | None
    frame_count: int
    # Permite reanudar una subida interrumpida sin reenviar frames.
    received_frame_ids: list[str]
    latest_job: JobSummary | None


# --- Frames ----------------------------------------------------------------

class Matrix(Strict):
    rows: int
    columns: int
    values: list[list[Finite]]
    convention: str

    @model_validator(mode="after")
    def _shape(self) -> "Matrix":
        if len(self.values) != self.rows or any(len(r) != self.columns for r in self.values):
            raise ValueError("values no coincide con rows x columns")
        return self


class FrameQualityIn(Strict):
    blur_variance: Finite
    mean_luma: Finite


class FrameMetadata(Strict):
    frame_id: Identifier
    file: str
    timestamp: Finite
    camera_transform: Matrix
    intrinsics: Matrix
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    tracking_state: str = Field(pattern=r"^(normal|not_available|limited_[a-z_]+)$")
    orientation: Literal["landscape_right", "landscape_left", "portrait", "portrait_upside_down"]
    zone: str | None = Field(default=None, max_length=32)
    quality: FrameQualityIn | None = None

    @model_validator(mode="after")
    def _contract(self) -> "FrameMetadata":
        # docs/contracts/capture-package.md
        if self.file != f"frames/{self.frame_id}.jpg":
            raise ValueError("file debe ser 'frames/<frame_id>.jpg'")
        t, k = self.camera_transform, self.intrinsics
        if (t.rows, t.columns, t.convention) != (4, 4, "arkit-camera-to-world"):
            raise ValueError("camera_transform debe ser 4x4 con convention 'arkit-camera-to-world'")
        if (k.rows, k.columns, k.convention) != (3, 3, "pixel"):
            raise ValueError("intrinsics debe ser 3x3 con convention 'pixel'")
        return self


class FrameBatchMetadata(Strict):
    frames: list[FrameMetadata] = Field(min_length=1)


class FrameBatchResponse(Strict):
    scan_id: str
    accepted: list[str]
    already_received: list[str]
    frame_count: int


# --- Comprobación de la referencia (006b) -------------------------------------

class ReferenceCheckRequest(Strict):
    # Subconjunto de frames ya subidos; si se omite, el backend elige frames
    # repartidos por timestamp hasta `check_max_frames`.
    frame_ids: list[Identifier] | None = Field(default=None, min_length=1)


class MarkerEvidence(Strict):
    marker_id: int
    observation_count: int
    frame_count: int
    view_angle_spread_deg: float | None
    position_rms_m: float | None


class ScaleEvidence(Strict):
    known_separation_m: float
    estimated_separation_m: float | None
    relative_difference: float | None
    consistent: bool | None


class CheckReason(Strict):
    code: str
    message: str
    marker_id: int | None


class ReferenceCheckResponse(Strict):
    scan_id: str
    # `true` si el escaneo puede cerrarse con la referencia; si no, repetir.
    sufficient: bool
    calibration_status: CalibrationStatus
    scale_source: ScaleSource
    metric_status: MetricStatus
    frames_checked: int
    frames_with_detections: int
    markers: list[MarkerEvidence]
    scale_evidence: ScaleEvidence
    reasons: list[CheckReason]
    ignored: dict[str, Any]


# --- Jobs ------------------------------------------------------------------

class ProcessRequest(Strict):
    # Parámetros del job (p. ej. de COLMAP en la Task 008); se registran tal cual.
    parameters: dict[str, int | float | str | bool] = Field(default_factory=dict, max_length=32)


class JobError(Strict):
    error_code: str
    message: str


class JobResponse(Strict):
    job_id: str
    scan_id: str
    processing_status: ProcessingStatus
    stage: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    parameters: dict[str, Any]
    error: JobError | None
    log: str
    artifacts: list[dict[str, Any]]


# --- Mediciones ------------------------------------------------------------

class MeasurementsResponse(Strict):
    scan_id: str
    scale_source: ScaleSource
    calibration_status: CalibrationStatus
    metric_status: MetricStatus
    # Las genera el worker (Task 010) con su `m_real` y su error ya aplicados;
    # vacío hasta que un job complete la etapa de mediciones.
    measurements: list[dict[str, Any]]
    references: list["MeasurementReference"]


class MeasurementReferenceCreate(Strict):
    # Identificador de la medición a la que se refiere `m_real`; la Task 010
    # define cómo se asignan. Se admite registrar `m_real` antes de que exista
    # la medición (spec 06).
    measurement_id: Identifier
    m_real: Finite = Field(gt=0, description="Medida real en metros")
    note: str | None = Field(default=None, max_length=500)


class MeasurementReference(MeasurementReferenceCreate):
    reference_id: str
    created_at: str


# --- Modelos ---------------------------------------------------------------

class SurfaceFinish(Strict):
    texture: Literal["", "plaster", "concrete", "brick", "tile", "wood"] = ""
    color: Annotated[str, Field(pattern=r"^(#[0-9A-Fa-f]{6})?$")] = ""


class EditApproval(Strict):
    signature: str = Field(min_length=88, max_length=88)


SurfaceIdentifier = Annotated[str, Field(pattern=r"^(wall|floor|ceiling)-[0-9]+$", max_length=64)]


class FinishDesign(Strict):
    revision: Annotated[int, Field(strict=True, ge=0)]
    surfaces: dict[SurfaceIdentifier, SurfaceFinish]


class FinishDesignUpdate(FinishDesign):
    job_id: Identifier


class FurnitureItem(Strict):
    item_id: Identifier
    kind: Literal["chair", "desk", "table", "sofa", "bed", "shelf"]
    x: Finite
    z: Finite
    width_m: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    depth_m: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    height_m: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    rotation_degrees: Annotated[float, Field(ge=0, lt=360, allow_inf_nan=False)]


class FurnitureDesign(Strict):
    revision: Annotated[int, Field(strict=True, ge=0)]
    objects: list[FurnitureItem]


class FurnitureDesignUpdate(FurnitureDesign):
    job_id: Identifier


class ModelsResponse(Strict):
    scan_id: str
    created_at: str
    publication_status: PublicationStatus
    job_id: str
    # Cada artefacto: name, kind, content_type, local_path, storage_key, size_bytes y sha256.
    # Si está publicado, la respuesta añade `url` (prefirmada, generada en esta petición) y
    # `url_expires_at`; esas URLs caducan y no se almacenan.
    artifacts: list[dict[str, Any]]
    finish_design: FinishDesign
    furniture_design: FurnitureDesign
    # Último fallo de publicación (`publication_status = FAILED`); `None` si no lo hay.
    publication_error: JobError | None = None


MeasurementsResponse.model_rebuild()
