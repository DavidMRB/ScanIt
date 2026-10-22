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

    # Escala por referencia (Task 006c). Criterios provisionales de consistencia, sin
    # calibrar con datos reales (se ajustan en el punto de control de la sección 11).
    # La escala por separación y la escala por lado impreso del marcador deben coincidir
    # dentro de `scale_max_relative_difference` para llegar a VALIDATED; por encima de
    # `scale_invalid_relative_difference` la referencia se declara INVALID.
    scale_max_reprojection_px: float = 3.0
    scale_min_triangulation_angle_deg: float = 5.0
    scale_max_relative_difference: float = 0.10
    scale_invalid_relative_difference: float = 0.50

    # Geometría con Open3D (Task 009). Los umbrales `*_ratio` son relativos a la diagonal
    # robusta de la nube (percentiles 2-98), así que valen con o sin escala métrica.
    # Son supuestos iniciales, sin calibrar con escaneos reales.
    geometry_min_points: int = 500
    geometry_seed: int = 0                       # RANSAC reproducible
    geometry_voxel_ratio: float = 0.005
    outlier_neighbors: int = 20
    outlier_std_ratio: float = 2.0
    gravity_max_mean_spread_deg: float = 15.0    # coherencia entre orientaciones ARKit y COLMAP
    plane_distance_ratio: float = 0.01
    plane_ransac_iterations: int = 1000
    plane_min_inlier_ratio: float = 0.03
    plane_max_count: int = 12
    plane_orientation_tolerance_deg: float = 15.0
    plane_merge_angle_deg: float = 10.0
    plane_merge_distance_ratio: float = 0.02
    plane_extent_percentile: float = 1.0
    min_room_height_ratio: float = 0.15
    corner_min_angle_deg: float = 30.0
    corner_extent_tolerance_ratio: float = 0.05
    crop_margin_ratio: float = 0.05              # margen del recorte a la envolvente de las superficies
    geometry_build_mesh: bool = True
    normal_radius_ratio: float = 0.03
    normal_max_neighbors: int = 30
    poisson_depth: int = 8
    poisson_density_trim_quantile: float = 0.05

    # COLMAP (Task 008). Perfil inicial conservador para 4 GB de VRAM. La build
    # instalada es "without CUDA": MVS exige una build con CUDA (ver MVS_CUDA_UNAVAILABLE).
    colmap_binary: str = "colmap"
    colmap_use_gpu: bool = False        # SIFT/matching en GPU; requiere build con CUDA
    colmap_gpu_index: int = 0
    colmap_num_threads: int = -1
    sfm_max_image_size: int = 1600
    sfm_max_num_features: int = 8192
    sfm_matcher: str = "exhaustive"     # "exhaustive" | "sequential"
    sfm_sequential_overlap: int = 10
    # Validación de imágenes registradas tras el SfM.
    min_registered_images: int = 10
    min_registered_ratio: float = 0.6
    mvs_enabled: bool = True
    mvs_max_image_size: int = 1000
    mvs_max_num_src_images: int = 8
    mvs_geom_consistency: bool = True
    # Ante falta de memoria de GPU se reduce `mvs_max_image_size` a la mitad
    # (nunca por debajo del mínimo) hasta `mvs_oom_retries` veces; luego falla.
    mvs_oom_retries: int = 2
    mvs_min_image_size: int = 400
    colmap_stage_timeout_seconds: float = 3600.0

    # Worker
    worker_poll_seconds: float = 1.0
    max_job_log_chars: int = 20000

    # Firebase Storage (Task 012). Todo viene del entorno; nada sensible se
    # escribe aquí ni en el repositorio. Sin bucket, la publicación queda
    # desactivada de forma explícita (`publication_status = NOT_PUBLISHED`).
    firebase_bucket: str = ""                    # SCANIT_FIREBASE_BUCKET
    # Ruta a la cuenta de servicio, FUERA del repositorio: SCANIT_FIREBASE_CREDENTIALS
    # (o la estándar GOOGLE_APPLICATION_CREDENTIALS). Es una ruta, nunca el contenido.
    firebase_credentials_path: str = ""
    # Orígenes del visor web que pueden leer el bucket (CORS): SCANIT_VIEWER_ORIGINS, separados por comas.
    viewer_origins: tuple[str, ...] = ()
    cors_max_age_seconds: int = 3600
    upload_timeout_seconds: float = 120.0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scanit.sqlite3"

    def scan_dir(self, scan_id: str) -> Path:
        return self.data_dir / "scans" / scan_id

    @classmethod
    def from_env(cls) -> "Settings":
        """`SCANIT_DATA_DIR` cambia el directorio de datos. El host/puerto se
        fijan al lanzar uvicorn; nunca se expone a Internet. La configuración de
        Firebase se lee de variables de entorno (ver los campos `firebase_*`)."""
        overrides: dict[str, object] = {}
        if data_dir := os.environ.get("SCANIT_DATA_DIR"):
            overrides["data_dir"] = Path(data_dir)
        if bucket := os.environ.get("SCANIT_FIREBASE_BUCKET", "").strip():
            overrides["firebase_bucket"] = bucket
        credentials = (os.environ.get("SCANIT_FIREBASE_CREDENTIALS")
                       or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
        if credentials:
            overrides["firebase_credentials_path"] = credentials
        origins = tuple(o.strip().rstrip("/") for o in os.environ.get("SCANIT_VIEWER_ORIGINS", "").split(",")
                        if o.strip())
        if origins:
            overrides["viewer_origins"] = origins
        return cls(**overrides)  # type: ignore[arg-type]
