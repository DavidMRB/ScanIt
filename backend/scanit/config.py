"""Configuración del backend. Todos los umbrales son ajustables (regla 7 de
docs/MVP-SCOPE.md); los valores por defecto son supuestos iniciales."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path = _BACKEND_DIR / "data"

    # Ingestión de frames
    max_frames_per_batch: int = 20
    max_frame_bytes: int = 15 * 1024 * 1024
    # Frames mínimos para crear un job.
    min_process_frames: int = 10

    # Referencia métrica (valores aceptados en PUT /metric-reference)
    allowed_aruco_dictionaries: tuple[str, ...] = ("DICT_4X4_50",)
    min_marker_side_m: float = 0.03
    max_marker_side_m: float = 0.50
    min_marker_separation_m: float = 0.30
    max_marker_separation_m: float = 5.0

    # Comprobación previa de la referencia (Task 006b). Criterios provisionales de
    # consistencia: no son umbrales de cobertura ni de precisión final, que se
    # validarán empíricamente (Tasks 010/017).
    check_max_frames: int = 60
    min_marker_pixels: float = 20.0
    max_reprojection_error_px: float = 3.0
    min_frames_per_marker: int = 3
    min_view_angle_spread_deg: float = 10.0
    max_marker_position_rms_m: float = 0.10
    max_separation_relative_difference: float = 0.15

    # Worker
    worker_poll_seconds: float = 1.0
    max_job_log_chars: int = 20000

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scanit.sqlite3"

    def scan_dir(self, scan_id: str) -> Path:
        return self.data_dir / "scans" / scan_id

    @classmethod
    def from_env(cls) -> "Settings":
        """`SCANIT_DATA_DIR` cambia el directorio de datos. El host/puerto se
        fijan al lanzar uvicorn; nunca se expone a Internet."""
        data_dir = os.environ.get("SCANIT_DATA_DIR")
        return cls(data_dir=Path(data_dir)) if data_dir else cls()
