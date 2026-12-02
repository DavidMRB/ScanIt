"""Configuración del backend. Todos los umbrales son ajustables (regla 7 de
docs/MVP-SCOPE.md); los valores por defecto son supuestos iniciales."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent


# Modo del modelo de un escaneo (parámetro de job `model_mode`): "structure" (habitación cerrada: suelo, techo
# y paredes; rápido y sin MVS), "detail" (malla densa; requiere MVS) o "both" (ambas capas; el más lento).
MODEL_MODES = ("structure", "detail", "both")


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

    # Hoja imprimible de la ScanIt Calibration Board (GET /calibration-board/sheet.pdf). La
    # board debe coincidir con `CalibrationBoardDefinition.scanItV1` de la app iOS. El lado por
    # defecto coincide con el valor inicial de la app; papel por defecto: carta.
    calibration_board_id: str = "scanit-v1"
    calibration_board_dictionary: str = "DICT_4X4_50"
    calibration_board_marker_ids: tuple[int, ...] = (0, 1)
    sheet_default_marker_side_m: float = 0.10
    sheet_default_paper: str = "letter"          # "letter" | "a4"
    sheet_margin_m: float = 0.010                # margen de página (la mayoría de impresoras imprime a 5-6 mm)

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

    # Envolvente cerrada de la habitación ("estructura"): las paredes se cortan en las esquinas por
    # intersección de planos y lo que no se observó se infiere y se marca `inferred` (ver shell.py).
    # Supuestos iniciales, sin calibrar con escaneos reales.
    shell_enabled: bool = True
    shell_min_walls: int = 3                      # paredes útiles mínimas para cerrar la habitación
    shell_duplicate_angle_deg: float = 10.0       # paredes casi paralelas con la misma orientación...
    shell_duplicate_overlap_ratio: float = 0.5    # ...cuyas extensiones se solapan al menos esto: la misma pared
    shell_corner_gap_ratio: float = 0.25          # distancia máxima extremo de pared–esquina (× diagonal)
    shell_parallel_angle_deg: float = 15.0        # paredes opuestas: el lado que falta se cierra en perpendicular
    ceiling_infer_percentile: float = 99.0        # techo inferido si no se detectó: percentil de y de la nube
    shell_cap_from_cloud: bool = False            # lado inferido: llevarlo hasta donde acaba la nube (no a mitad de las paredes)
    shell_cap_percentile: float = 98.0            # percentil de la nube (a lo largo de la pared) donde se coloca
    shell_orthogonalize_deg: float = 0.0          # >0: paredes a menos de estos grados de los ejes dominantes
                                                  # (múltiplos de 90°) se enderezan; 0 desactiva (valor del servidor)
    shell_align_switch_deg: float = 20.0          # tolerancia cuando el job pide `align_walls = true` (interruptor)
    shell_side_vote_ratio: float = 0.15           # orientación de las paredes: puntos de suelo/techo a esta
    shell_side_vote_min_points: int = 30          # distancia (× diagonal), con al menos estos puntos
    shell_side_vote_majority: float = 0.75        # y esta proporción en un lado; si no, la cámara más cercana
    default_model_mode: str = "structure"         # "structure" | "detail" | "both"
    normal_radius_ratio: float = 0.03
    normal_max_neighbors: int = 30
    poisson_depth: int = 8
    poisson_density_trim_quantile: float = 0.05

    # Proyección de fotos sobre Estructura (Task 016e).
    structure_photos_enabled: bool = True
    structure_photo_tile_size: int = 512
    structure_photo_max_views: int = 8
    structure_photo_min_view_cosine: float = 0.35
    structure_photo_occlusion_ratio: float = 0.10
    structure_photo_min_coverage: float = 0.05
    structure_photo_feather_pixels: int = 16
    structure_photo_color_tolerance: float = 35.0
    structure_photo_jpeg_quality: int = 90

    # COLMAP (Task 008). Perfil inicial conservador para 4 GB de VRAM. La build
    # instalada es "without CUDA": MVS exige una build con CUDA (ver MVS_CUDA_UNAVAILABLE).
    colmap_binary: str = "colmap"
    # Ejecutable solo para las etapas densas (MVS). Vacío: usa `colmap_binary`. Permite un COLMAP
    # con CUDA (p. ej. scripts/colmap-docker.sh) sin cambiar el del SfM.
    colmap_mvs_binary: str = ""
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
    colmap_stage_timeout_seconds: float = 7200.0

    # Worker
    worker_poll_seconds: float = 1.0
    max_job_log_chars: int = 20000

    # Almacenamiento de artefactos: Cloudflare R2, API compatible con S3 (Tasks 012/012b).
    # Todo viene del entorno; nada sensible se escribe aquí ni en el repositorio. Sin ninguna
    # variable `SCANIT_R2_*` la publicación queda desactivada de forma explícita
    # (`publication_status = NOT_PUBLISHED`); con la configuración incompleta el arranque falla.
    r2_bucket: str = ""                          # SCANIT_R2_BUCKET (bucket PRIVADO)
    r2_endpoint: str = ""                        # SCANIT_R2_ENDPOINT, p. ej. https://<cuenta>.r2.cloudflarestorage.com
    # Secretos: `repr=False` evita que aparezcan al imprimir o registrar `Settings`.
    r2_access_key_id: str = field(default="", repr=False)        # SCANIT_R2_ACCESS_KEY_ID
    r2_secret_access_key: str = field(default="", repr=False)    # SCANIT_R2_SECRET_ACCESS_KEY
    # Orígenes del visor web que pueden leer el bucket (CORS): SCANIT_VIEWER_ORIGINS, separados por comas.
    viewer_origins: tuple[str, ...] = ()
    cors_max_age_seconds: int = 3600
    upload_timeout_seconds: float = 120.0
    deletion_proof_lifetime_seconds: int = 120
    edit_challenge_lifetime_seconds: int = 120
    edit_session_lifetime_seconds: int = 1800
    edit_write_proof_lifetime_seconds: int = 120
    furniture_max_items: int = 100
    furniture_max_dimension_m: float = 20.0
    # Vigencia de las URLs prefirmadas que genera `GET /models` bajo demanda (máximo de S3/R2: 7 días).
    presigned_url_ttl_seconds: int = 900

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scanit.sqlite3"

    def scan_dir(self, scan_id: str) -> Path:
        return self.data_dir / "scans" / scan_id

    @classmethod
    def from_env(cls) -> "Settings":
        """`SCANIT_DATA_DIR` cambia el directorio de datos. `SCANIT_MVS_ENABLED`
        (`true`/`false`) activa o desactiva el MVS de COLMAP. `SCANIT_COLMAP_BINARY` cambia el
        ejecutable de COLMAP y `SCANIT_COLMAP_MVS_BINARY` el de las etapas densas (p. ej. `scripts/colmap-docker.sh`). El host/puerto se
        fijan al lanzar uvicorn; nunca se expone a Internet. La configuración de
        R2 se lee de variables de entorno (ver los campos `r2_*`)."""
        overrides: dict[str, object] = {}
        if data_dir := os.environ.get("SCANIT_DATA_DIR"):
            overrides["data_dir"] = Path(data_dir)
        for field_name, variable in (("r2_bucket", "SCANIT_R2_BUCKET"), ("r2_endpoint", "SCANIT_R2_ENDPOINT"),
                                     ("r2_access_key_id", "SCANIT_R2_ACCESS_KEY_ID"),
                                     ("r2_secret_access_key", "SCANIT_R2_SECRET_ACCESS_KEY")):
            if value := os.environ.get(variable, "").strip():
                overrides[field_name] = value
        if binary := os.environ.get("SCANIT_COLMAP_BINARY", "").strip():
            overrides["colmap_binary"] = binary
        if mvs_binary := os.environ.get("SCANIT_COLMAP_MVS_BINARY", "").strip():
            overrides["colmap_mvs_binary"] = mvs_binary
        if mode := os.environ.get("SCANIT_MODEL_MODE", "").strip():
            if mode not in MODEL_MODES:
                raise ValueError(f"SCANIT_MODEL_MODE debe ser uno de {MODEL_MODES} (recibido: {mode!r}).")
            overrides["default_model_mode"] = mode
        if mvs := os.environ.get("SCANIT_MVS_ENABLED", "").strip():
            flags = {"true": True, "1": True, "false": False, "0": False}
            if mvs.lower() not in flags:
                raise ValueError(f"SCANIT_MVS_ENABLED debe ser true o false (recibido: {mvs!r}).")
            overrides["mvs_enabled"] = flags[mvs.lower()]
        if ttl := os.environ.get("SCANIT_PRESIGNED_URL_TTL_SECONDS", "").strip():
            overrides["presigned_url_ttl_seconds"] = int(ttl)
        for parameter in ("edit_challenge_lifetime_seconds", "edit_session_lifetime_seconds",
                          "edit_write_proof_lifetime_seconds", "furniture_max_items", "furniture_max_dimension_m"):
            variable = f"SCANIT_{parameter.upper()}"
            if raw := os.environ.get(variable, "").strip():
                value = float(raw) if parameter.endswith("_m") else int(raw)
                if not 0 < value < float("inf"):
                    raise ValueError(f"{variable} debe ser un número positivo y finito.")
                overrides[parameter] = value
        origins = tuple(o.strip().rstrip("/") for o in os.environ.get("SCANIT_VIEWER_ORIGINS", "").split(",")
                        if o.strip())
        if origins:
            overrides["viewer_origins"] = origins
        return cls(**overrides)  # type: ignore[arg-type]
