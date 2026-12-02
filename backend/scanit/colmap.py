"""Integración con COLMAP (Task 008): SfM y MVS como etapas separables, con
workspace por job, logs por etapa y errores explícitos.

Sistemas de coordenadas: las poses exportadas son las de COLMAP, es decir
mundo-a-cámara con ejes de cámara OpenCV (x derecha, y abajo, z delante),
cuaternión (w, x, y, z) y traslación `tvec`. No se convierten aquí; la
conversión a `scanit-right-handed-y-up` y la escala son de las Tasks 006c/009.
La escala de COLMAP es arbitraria (no métrica).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .config import MODEL_MODES, Settings
from .pipeline_error import PipelineError

Log = Callable[[str], None]

# Parámetros que un job puede sobrescribir y su tipo (`POST /process`).
JOB_PARAMETER_TYPES: dict[str, type] = {
    "sfm_max_image_size": int,
    "sfm_matcher": str,
    "use_gpu": bool,
    "gpu_index": int,
    "run_mvs": bool,
    "mvs_max_image_size": int,
    "mvs_max_num_src_images": int,
    "mvs_geom_consistency": bool,
    "model_mode": str,
    "align_walls": bool,       # interruptor de la app: endereza las paredes casi perpendiculares (shell.py)
    "room_shape": str,
}
MATCHERS = ("exhaustive", "sequential")
ROOM_SHAPES = ("auto", "rectangular", "irregular")


def validate_job_parameters(parameters: dict[str, Any]) -> None:
    """Lanza `ValueError` con un mensaje claro si un parámetro es desconocido o
    inválido."""
    for key, value in parameters.items():
        expected = JOB_PARAMETER_TYPES.get(key)
        if expected is None:
            raise ValueError(f"parámetro desconocido '{key}'; admitidos: {sorted(JOB_PARAMETER_TYPES)}")
        if type(value) is not expected:
            raise ValueError(f"'{key}' debe ser {expected.__name__}")
        if expected is int and value < (0 if key == "gpu_index" else 1):
            raise ValueError(f"'{key}' fuera de rango")
    if parameters.get("sfm_matcher", "exhaustive") not in MATCHERS:
        raise ValueError(f"'sfm_matcher' debe ser uno de {MATCHERS}")
    if parameters.get("model_mode", MODEL_MODES[0]) not in MODEL_MODES:
        raise ValueError(f"'model_mode' debe ser uno de {MODEL_MODES}")
    if parameters.get("room_shape", "auto") not in ROOM_SHAPES:
        raise ValueError(f"'room_shape' debe ser uno de {ROOM_SHAPES}")


def resolve_model_mode(settings: Settings, job_parameters: dict[str, Any]) -> str:
    """Modo del modelo del job (`model_mode`) o el del servidor (`default_model_mode`)."""
    validate_job_parameters(job_parameters)
    return job_parameters.get("model_mode", settings.default_model_mode)


@dataclass(frozen=True)
class ColmapParams:
    binary: str
    use_gpu: bool
    gpu_index: int
    num_threads: int
    sfm_max_image_size: int
    sfm_max_num_features: int
    sfm_matcher: str
    sequential_overlap: int
    min_registered_images: int
    min_registered_ratio: float
    run_mvs: bool
    mvs_max_image_size: int
    mvs_max_num_src_images: int
    mvs_geom_consistency: bool
    mvs_oom_retries: int
    mvs_min_image_size: int
    stage_timeout: float
    mvs_binary: str = ""   # vacío: el mismo `binary` (ver `Settings.colmap_mvs_binary`)

    @classmethod
    def resolve(cls, settings: Settings, job_parameters: dict[str, Any]) -> "ColmapParams":
        """Configuración del servidor con los parámetros del job encima."""
        validate_job_parameters(job_parameters)
        p = job_parameters
        return cls(
            binary=settings.colmap_binary,
            use_gpu=p.get("use_gpu", settings.colmap_use_gpu),
            gpu_index=p.get("gpu_index", settings.colmap_gpu_index),
            num_threads=settings.colmap_num_threads,
            sfm_max_image_size=p.get("sfm_max_image_size", settings.sfm_max_image_size),
            sfm_max_num_features=settings.sfm_max_num_features,
            sfm_matcher=p.get("sfm_matcher", settings.sfm_matcher),
            sequential_overlap=settings.sfm_sequential_overlap,
            min_registered_images=settings.min_registered_images,
            min_registered_ratio=settings.min_registered_ratio,
            # La estructura sale de la nube dispersa: el MVS (lento) solo hace falta para el detalle.
            run_mvs=p.get("run_mvs", settings.mvs_enabled and resolve_model_mode(settings, p) != "structure"),
            mvs_max_image_size=p.get("mvs_max_image_size", settings.mvs_max_image_size),
            mvs_max_num_src_images=p.get("mvs_max_num_src_images", settings.mvs_max_num_src_images),
            mvs_geom_consistency=p.get("mvs_geom_consistency", settings.mvs_geom_consistency),
            mvs_oom_retries=settings.mvs_oom_retries,
            mvs_min_image_size=settings.mvs_min_image_size,
            stage_timeout=settings.colmap_stage_timeout_seconds,
            mvs_binary=settings.colmap_mvs_binary,
        )


class ColmapRunner:
    """Ejecuta subcomandos de COLMAP; la salida completa va a `logs/<etapa>.log`."""

    def __init__(self, params: ColmapParams, log_dir: Path, log: Log):
        self.params = params
        self.log_dir = log_dir
        self.log = log
        log_dir.mkdir(parents=True, exist_ok=True)

    def run(self, stage: str, command: str, args: list[str], binary: str | None = None) -> str:
        """Devuelve la salida. Falla con `COLMAP_<ETAPA>_FAILED` o
        `COLMAP_<ETAPA>_TIMEOUT` (nunca se ignora un código de salida).
        `binary` sustituye al ejecutable configurado solo en esta llamada."""
        code = stage.upper()
        binary = binary or self.params.binary
        log_file = self.log_dir / f"{stage}.log"
        cmd = [binary, command, *args]
        self.log(f"[{stage}] {' '.join(cmd)}")
        try:
            with log_file.open("w", encoding="utf-8") as out:
                proc = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT,
                                      timeout=self.params.stage_timeout, check=False)
        except FileNotFoundError as exc:
            raise PipelineError("COLMAP_NOT_FOUND", f"No se encontró el ejecutable '{binary}'.") from exc
        except subprocess.TimeoutExpired as exc:
            raise PipelineError(f"COLMAP_{code}_TIMEOUT",
                                f"La etapa '{stage}' superó {self.params.stage_timeout:.0f} s.") from exc
        output = log_file.read_text(encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            tail = "\n".join(output.strip().splitlines()[-15:])
            self.log(f"[{stage}] código de salida {proc.returncode}\n{tail}")
            raise PipelineError(f"COLMAP_{code}_FAILED",
                                f"La etapa '{stage}' terminó con código {proc.returncode}. Log: {log_file}")
        return output


def colmap_has_cuda(binary: str) -> bool:
    """`colmap -h` indica 'with CUDA' o 'without CUDA' en su cabecera."""
    try:
        text = subprocess.run([binary, "-h"], capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError as exc:
        raise PipelineError("COLMAP_NOT_FOUND", f"No se encontró el ejecutable '{binary}'.") from exc
    banner = (text.stdout + text.stderr)
    if "without CUDA" in banner:
        return False
    if "with CUDA" in banner:
        return True
    # Ni "with" ni "without": el ejecutable no llegó a imprimir su cabecera (p. ej. Docker no
    # disponible). Se informa del motivo real en vez de suponer que no hay CUDA.
    tail = "\n".join(banner.strip().splitlines()[-8:])
    raise PipelineError("COLMAP_BANNER_UNRECOGNIZED",
                        f"'{binary} -h' no devolvió la cabecera de COLMAP (código {text.returncode}):\n{tail}")


# --- SfM -------------------------------------------------------------------

@dataclass
class SfmResult:
    model_dir: Path
    registered_frame_ids: list[str]
    unregistered_frame_ids: list[str]
    num_points3d: int
    mean_reprojection_error_px: float | None
    model_count: int
    poses_file: Path

    def summary(self) -> dict[str, Any]:
        return {
            "model_dir": str(self.model_dir),
            "registered_count": len(self.registered_frame_ids),
            "unregistered_frame_ids": self.unregistered_frame_ids,
            "num_points3d": self.num_points3d,
            "mean_reprojection_error_px": self.mean_reprojection_error_px,
            "model_count": self.model_count,
            "poses_file": str(self.poses_file),
        }


def _camera_from_frames(frames: list[dict[str, Any]]) -> tuple[list[float], tuple[int, int]]:
    sizes = {(f["image_width"], f["image_height"]) for f in frames}
    if len(sizes) != 1:
        raise PipelineError("INCONSISTENT_IMAGE_SIZE", f"Los frames tienen tamaños distintos: {sorted(sizes)}.")
    k = frames[0]["intrinsics"]["values"]
    return [k[0][0], k[1][1], k[0][2], k[1][2]], sizes.pop()


def run_sfm(workspace: Path, images_dir: Path, frames: list[dict[str, Any]],
            runner: ColmapRunner, params: ColmapParams, log: Log) -> SfmResult:
    """Extracción de características, matching y mapper. Usa los intrínsecos de
    ARKit (PINHOLE, una cámara) como valor inicial; COLMAP puede refinar la
    focal. `images_dir` contiene `<frame_id>.jpg`."""
    camera_params, (width, height) = _camera_from_frames(frames)
    database = workspace / "database.db"
    sparse = workspace / "sparse"
    for stale in (database, sparse):
        shutil.rmtree(stale, ignore_errors=True) if stale.is_dir() else stale.unlink(missing_ok=True)
    sparse.mkdir(parents=True)
    gpu = "1" if params.use_gpu else "0"
    threads = str(params.num_threads)

    runner.run("sfm_features", "feature_extractor", [
        "--database_path", str(database), "--image_path", str(images_dir),
        "--ImageReader.camera_model", "PINHOLE", "--ImageReader.single_camera", "1",
        "--ImageReader.camera_params", ",".join(f"{v:.6f}" for v in camera_params),
        "--SiftExtraction.max_image_size", str(params.sfm_max_image_size),
        "--SiftExtraction.max_num_features", str(params.sfm_max_num_features),
        "--SiftExtraction.use_gpu", gpu, "--SiftExtraction.gpu_index", str(params.gpu_index),
        "--SiftExtraction.num_threads", threads,
    ])
    matching = ["--database_path", str(database), "--SiftMatching.use_gpu", gpu,
                "--SiftMatching.gpu_index", str(params.gpu_index), "--SiftMatching.num_threads", threads]
    if params.sfm_matcher == "sequential":
        matching += ["--SequentialMatching.overlap", str(params.sequential_overlap)]
    runner.run("sfm_matching", f"{params.sfm_matcher}_matcher", matching)
    runner.run("sfm_mapper", "mapper", [
        "--database_path", str(database), "--image_path", str(images_dir), "--output_path", str(sparse),
        "--Mapper.num_threads", threads,
    ])

    models = sorted(p for p in sparse.iterdir() if p.is_dir())
    if not models:
        raise PipelineError("SFM_NO_MODEL", "COLMAP no produjo ningún modelo; las imágenes no se pudieron registrar.")

    best: tuple[int, Path, dict[str, Any]] | None = None
    for model in models:
        parsed = _read_model(runner, model, f"sfm_export_{model.name}")
        if best is None or len(parsed["images"]) > best[0]:
            best = (len(parsed["images"]), model, parsed)
    assert best is not None
    _, model_dir, parsed = best

    all_ids = sorted(f["frame_id"] for f in frames)
    registered = sorted(i["frame_id"] for i in parsed["images"])
    unregistered = sorted(set(all_ids) - set(registered))
    log(f"SfM: {len(registered)}/{len(all_ids)} imágenes registradas en {len(models)} modelo(s); "
        f"{parsed['num_points3d']} puntos 3D")
    if unregistered:
        log(f"SfM: imágenes no registradas: {', '.join(unregistered)}")

    poses_file = workspace / "poses.json"
    poses_file.write_text(json.dumps({
        "convention": "colmap-world-to-camera",
        "camera_model": "PINHOLE",
        "camera_params": parsed["camera_params"] or camera_params,
        "image_size": [width, height],
        "images": parsed["images"],
    }, indent=2), encoding="utf-8")

    needed = max(params.min_registered_images, int(params.min_registered_ratio * len(all_ids) + 0.9999))
    if len(registered) < needed:
        raise PipelineError(
            "SFM_TOO_FEW_REGISTERED_IMAGES",
            f"Solo se registraron {len(registered)} de {len(all_ids)} imágenes (mínimo {needed}). "
            f"No registradas: {', '.join(unregistered)}")
    return SfmResult(model_dir, registered, unregistered, parsed["num_points3d"],
                     parsed["mean_reprojection_error_px"], len(models), poses_file)


def _read_model(runner: ColmapRunner, model_dir: Path, stage: str) -> dict[str, Any]:
    txt = model_dir.parent / f"{model_dir.name}_txt"
    txt.mkdir(exist_ok=True)
    runner.run(stage, "model_converter",
               ["--input_path", str(model_dir), "--output_path", str(txt), "--output_type", "TXT"])
    return parse_text_model(txt)


def parse_text_model(txt_dir: Path) -> dict[str, Any]:
    """Lee `cameras.txt`, `images.txt` y `points3D.txt` de COLMAP."""
    camera_params: list[float] | None = None
    for line in (txt_dir / "cameras.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            camera_params = [float(v) for v in line.split()[4:]]
            break

    lines = [ln for ln in (txt_dir / "images.txt").read_text().splitlines() if not ln.startswith("#")]
    images = []
    for header in lines[0::2]:  # cada imagen: línea de pose + línea de puntos 2D (puede ser vacía)
        if not header.strip():
            continue
        parts = header.split()
        images.append({
            "frame_id": Path(parts[9]).stem,
            "qvec_wxyz": [float(v) for v in parts[1:5]],
            "tvec": [float(v) for v in parts[5:8]],
        })

    errors = []
    for line in (txt_dir / "points3D.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            errors.append(float(line.split()[7]))
    return {
        "camera_params": camera_params,
        "images": images,
        "num_points3d": len(errors),
        "mean_reprojection_error_px": sum(errors) / len(errors) if errors else None,
    }


# --- MVS -------------------------------------------------------------------

_OOM = re.compile(r"out of memory|cudaErrorMemoryAllocation|CUDA_ERROR_OUT_OF_MEMORY", re.IGNORECASE)


@dataclass
class MvsResult:
    fused_ply: Path
    num_points: int
    max_image_size: int
    attempts: list[int] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"fused_ply": str(self.fused_ply), "num_points": self.num_points,
                "max_image_size": self.max_image_size, "attempted_max_image_sizes": self.attempts}


def ply_vertex_count(path: Path) -> int:
    with path.open("rb") as f:
        for raw in f:
            line = raw.decode("ascii", errors="replace").strip()
            if line.startswith("element vertex"):
                return int(line.split()[2])
            if line == "end_header":
                break
    raise PipelineError("MVS_INVALID_PLY", f"No se pudo leer el número de vértices de {path}.")


def run_mvs(workspace: Path, images_dir: Path, sfm: SfmResult,
            runner: ColmapRunner, params: ColmapParams, log: Log) -> MvsResult:
    """Undistortion, PatchMatch stereo y fusión. Requiere una build con CUDA.
    Ante falta de memoria de GPU reduce `max_image_size` a la mitad (hasta
    `mvs_oom_retries` veces); si no basta, falla con `MVS_OUT_OF_GPU_MEMORY`."""
    binary = params.mvs_binary or params.binary
    if not colmap_has_cuda(binary):
        raise PipelineError(
            "MVS_CUDA_UNAVAILABLE",
            "Esta build de COLMAP no tiene CUDA, por lo que PatchMatch stereo no puede ejecutarse. "
            "Instala una build con CUDA o desactiva MVS con run_mvs=false.")

    dense = workspace / "dense"
    size = params.mvs_max_image_size
    attempts: list[int] = []
    for attempt in range(params.mvs_oom_retries + 1):
        attempts.append(size)
        shutil.rmtree(dense, ignore_errors=True)
        runner.run("mvs_undistort", "image_undistorter", [
            "--image_path", str(images_dir), "--input_path", str(sfm.model_dir),
            "--output_path", str(dense), "--output_type", "COLMAP", "--max_image_size", str(size)],
            binary=binary)
        _write_patch_match_cfg(dense, sfm.registered_frame_ids, params.mvs_max_num_src_images)
        try:
            runner.run("mvs_patch_match", "patch_match_stereo", [
                "--workspace_path", str(dense), "--workspace_format", "COLMAP",
                "--PatchMatchStereo.max_image_size", str(size),
                "--PatchMatchStereo.gpu_index", str(params.gpu_index),
                "--PatchMatchStereo.geom_consistency", "true" if params.mvs_geom_consistency else "false"],
                binary=binary)
            break
        except PipelineError as exc:
            log_text = (runner.log_dir / "mvs_patch_match.log").read_text(encoding="utf-8", errors="replace")
            if exc.error_code != "COLMAP_MVS_PATCH_MATCH_FAILED" or not _OOM.search(log_text):
                raise
            smaller = size // 2
            if attempt == params.mvs_oom_retries or smaller < params.mvs_min_image_size:
                raise PipelineError(
                    "MVS_OUT_OF_GPU_MEMORY",
                    f"PatchMatch se quedó sin memoria de GPU con max_image_size={size} "
                    f"(intentos: {attempts}).") from exc
            log(f"MVS: sin memoria de GPU con max_image_size={size}; reduciendo a {smaller}")
            size = smaller

    fused = dense / "fused.ply"
    runner.run("mvs_fusion", "stereo_fusion", [
        "--workspace_path", str(dense), "--workspace_format", "COLMAP",
        "--input_type", "geometric" if params.mvs_geom_consistency else "photometric",
        "--output_path", str(fused)], binary=binary)
    if not fused.is_file():
        raise PipelineError("MVS_NO_OUTPUT", "stereo_fusion no generó fused.ply.")
    count = ply_vertex_count(fused)
    if count == 0:
        raise PipelineError("MVS_EMPTY_POINT_CLOUD", "La nube densa está vacía.")
    log(f"MVS: nube densa con {count} puntos (max_image_size={size})")
    return MvsResult(fused, count, size, attempts)


def _write_patch_match_cfg(dense: Path, frame_ids: list[str], max_src: int) -> None:
    """`patch-match.cfg` con el número de imágenes fuente configurado."""
    cfg = dense / "stereo" / "patch-match.cfg"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("".join(f"{fid}.jpg\n__auto__, {max_src}\n" for fid in frame_ids), encoding="utf-8")


# --- Etapa completa --------------------------------------------------------

def reconstruct(workspace: Path, images_dir: Path, frames: list[dict[str, Any]],
                params: ColmapParams, log: Log, on_stage: Callable[[str], None] = lambda _: None,
                *, on_sfm_ready: Callable[[SfmResult], None] | None = None) -> dict[str, Any]:
    """SfM, validación opcional del modelo disperso y, si `run_mvs`, MVS.
    Escribe y devuelve `colmap_result.json`."""
    workspace.mkdir(parents=True, exist_ok=True)
    runner = ColmapRunner(params, workspace / "logs", log)
    on_stage("sfm")
    sfm = run_sfm(workspace, images_dir, frames, runner, params, log)
    result: dict[str, Any] = {
        "coordinate_note": "poses COLMAP mundo-a-cámara (ejes OpenCV); escala arbitraria, no métrica",
        "sfm": sfm.summary(),
        "mvs": {"status": "skipped", "reason": "run_mvs=false"},
    }
    (workspace / "colmap_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if on_sfm_ready is not None:
        on_sfm_ready(sfm)
    if params.run_mvs:
        on_stage("mvs")
        mvs = run_mvs(workspace, images_dir, sfm, runner, params, log)
        result["mvs"] = {"status": "completed", **mvs.summary()}
        (workspace / "colmap_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
