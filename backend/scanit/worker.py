"""Worker separado: recoge jobs `QUEUED` del `JobStore` y ejecuta el pipeline.
Ejecutar con `python -m scanit.worker`.

El pipeline real (COLMAP, escala, Open3D, GLB) llega en las Tasks 008-011. Hasta
entonces el pipeline por defecto falla de forma explícita; no simula resultados.
"""

from __future__ import annotations

import json
import logging
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import open3d as o3d

from .aruco import ArucoError
from .colmap import ColmapParams, reconstruct
from .config import Settings
from .geometry import GeometryResult, load_cloud, process_geometry
from .measurements import MeasurementError, build_measurements
from .pipeline_error import PipelineError
from .scale import estimate_scale, unscaled_result
from .statuses import CalibrationStatus, ProcessingStatus, ReferenceDecision, ScaleSource
from .store import JobStore

logger = logging.getLogger("scanit.worker")


@dataclass
class JobContext:
    store: JobStore
    settings: Settings
    job: dict[str, Any]

    @property
    def scan_dir(self) -> Path:
        return self.settings.scan_dir(self.job["scan_id"])

    def set_status(self, status: ProcessingStatus, stage: str | None = None) -> None:
        self.store.set_job_status(self.job["job_id"], status, stage)

    def log(self, text: str) -> None:
        logger.info("[%s] %s", self.job["job_id"], text)
        self.store.append_job_log(self.job["job_id"], text)

    def complete(self, artifacts: list[dict[str, Any]]) -> None:
        self.store.complete_job(self.job["job_id"], artifacts)


Pipeline = Callable[[JobContext], None]


def unimplemented_pipeline(ctx: JobContext) -> None:
    raise PipelineError("PIPELINE_NOT_IMPLEMENTED",
                        "El pipeline de reconstrucción aún no está implementado (Tasks 008-011).")


def scale_stage(ctx: JobContext, colmap_workspace: Path) -> dict[str, Any]:
    """Escala del escaneo (Task 006c). Con `use_reference` estima la escala con
    los marcadores de este escaneo; con `defer_reference` el resultado es
    `unscaled`. Una referencia insuficiente o inválida no hace fallar el job:
    el modelo se puede generar, pero sin escala validada. Guarda `scale.json`
    junto al workspace de COLMAP y actualiza el estado del escaneo."""
    scan_id = ctx.job["scan_id"]
    ctx.set_status(ProcessingStatus.SCALING, "scale")
    scan = ctx.store.get_scan(scan_id)
    reference = scan["metric_reference"] if scan else None
    if not reference or reference["decision"] != ReferenceDecision.USE_REFERENCE.value:
        result = unscaled_result(scan_id, CalibrationStatus(scan["calibration_status"]), [{
            "code": "REFERENCE_DEFERRED", "marker_id": None,
            "message": "El usuario eligió 'Hacerlo después'; el modelo queda sin escala."}])
    else:
        poses_file = colmap_workspace / "poses.json"
        if not poses_file.is_file():
            raise PipelineError("POSES_NOT_FOUND", f"No existe {poses_file}; falta la reconstrucción SfM.")
        try:
            result = estimate_scale(scan_id, reference, json.loads(poses_file.read_text(encoding="utf-8")),
                                    ctx.store.frame_metadata(scan_id), ctx.scan_dir / "frames", ctx.settings)
        except ArucoError as exc:
            raise PipelineError(exc.error_code, exc.message) from exc
    (colmap_workspace.parent / "scale.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    ctx.store.save_scale_result(scan_id, ctx.job["job_id"], result, ScaleSource(result["scale_source"]),
                                CalibrationStatus(result["calibration_status"]))
    ctx.log(f"Escala: {result['scale_source']} / {result['calibration_status']} / {result['metric_status']}; "
            f"factor={result['scale_factor']}")
    for reason in result["reasons"]:
        ctx.log(f"Escala: {reason['code']}: {reason['message']}")
    return result


def geometry_stage(ctx: JobContext, colmap_workspace: Path, scale: dict[str, Any]) -> GeometryResult:
    """Geometría con Open3D (Task 009): orientación por gravedad, escala de la
    Task 006c, limpieza, planos, esquinas y malla. Escribe `cloud.ply`,
    `mesh.ply` y `geometry.json` en `jobs/<job_id>/geometry/`."""
    ctx.set_status(ProcessingStatus.SCALING, "geometry")
    poses_file = colmap_workspace / "poses.json"
    if not poses_file.is_file():
        raise PipelineError("POSES_NOT_FOUND", f"No existe {poses_file}; falta la reconstrucción SfM.")
    poses = json.loads(poses_file.read_text(encoding="utf-8"))
    points, colors, source, warnings = load_cloud(colmap_workspace, ctx.settings)
    ctx.log(f"Geometría: {len(points)} puntos ({source}); escala {scale['scale_factor']}")
    result = process_geometry(points, colors, poses["images"], ctx.store.frame_metadata(ctx.job["scan_id"]),
                              scale["scale_factor"], ctx.settings, source, warnings)
    out = colmap_workspace.parent / "geometry"
    out.mkdir(parents=True, exist_ok=True)
    o3d.io.write_point_cloud(str(out / "cloud.ply"), result.cloud)
    if result.mesh is not None:
        o3d.io.write_triangle_mesh(str(out / "mesh.ply"), result.mesh)
    (out / "geometry.json").write_text(json.dumps(result.summary(), indent=2), encoding="utf-8")
    for warning in result.warnings:
        ctx.log(f"Geometría: {warning['code']}: {warning['message']}")
    ctx.log(f"Geometría: {len(result.spatial_result['surfaces'])} superficies, "
            f"{result.quality['corner_count']} esquinas; salida en {out}")
    return result


def measuring_stage(ctx: JobContext, colmap_workspace: Path, geometry: GeometryResult) -> list[dict[str, Any]]:
    """Mediciones (Task 010) sobre la geometría y el estado de escala del
    escaneo. Se conservan también las aproximadas y las sin escala, con su
    unidad y su `metric_status`. Guarda `measurements.json` y las mediciones en
    el `JobStore`; el `m_real` y el error se aplican al leer."""
    ctx.set_status(ProcessingStatus.MEASURING, "measurements")
    scan = ctx.store.get_scan(ctx.job["scan_id"])
    try:
        measurements = build_measurements(geometry.spatial_result, ScaleSource(scan["scale_source"]),
                                          CalibrationStatus(scan["calibration_status"]))
    except MeasurementError as exc:
        raise PipelineError(exc.error_code, exc.message) from exc
    (colmap_workspace.parent / "measurements.json").write_text(json.dumps(measurements, indent=2), encoding="utf-8")
    ctx.store.replace_measurements(ctx.job["scan_id"], measurements)
    ctx.log(f"Mediciones: {len(measurements)} ({scan['scale_source']} / {scan['calibration_status']})")
    return measurements


def colmap_pipeline(ctx: JobContext) -> None:
    """Reconstrucción COLMAP (Task 008), escala (006c), geometría (009) y
    mediciones (010). El GLB y `result.json` (Task 011) aún no existen, así que
    el job termina en `FAILED` explícito; los artefactos quedan en disco."""
    params = ColmapParams.resolve(ctx.settings, ctx.job["parameters"])
    frames = ctx.store.frame_metadata(ctx.job["scan_id"])
    workspace = ctx.scan_dir / "jobs" / ctx.job["job_id"] / "colmap"
    ctx.set_status(ProcessingStatus.RECONSTRUCTING, "sfm")
    reconstruct(workspace, ctx.scan_dir / "frames", frames, params, ctx.log,
                on_stage=lambda stage: ctx.set_status(ProcessingStatus.RECONSTRUCTING, stage))
    ctx.log(f"Reconstrucción COLMAP completada en {workspace}")
    scale = scale_stage(ctx, workspace)
    geometry = geometry_stage(ctx, workspace, scale)
    measuring_stage(ctx, workspace, geometry)
    raise PipelineError(
        "PIPELINE_NOT_IMPLEMENTED",
        "Reconstrucción, escala, geometría y mediciones completadas; el GLB y result.json "
        "(Task 011) aún no están implementados.")


def run_once(store: JobStore, settings: Settings, pipeline: Pipeline) -> bool:
    """Procesa a lo sumo un job. Devuelve `False` si no había ninguno."""
    job = store.claim_next_job()
    if job is None:
        return False
    ctx = JobContext(store, settings, job)
    ctx.log("Job recogido por el worker")
    try:
        pipeline(ctx)
        # El pipeline debe terminar llamando a `ctx.complete(...)`.
        final = store.get_job(job["job_id"])
        if final and final["processing_status"] != ProcessingStatus.COMPLETED.value:
            raise PipelineError("PIPELINE_DID_NOT_COMPLETE", "El pipeline terminó sin marcar el job como completado.")
    except PipelineError as exc:
        ctx.log(f"Error: {exc.error_code}: {exc.message}")
        store.fail_job(job["job_id"], exc.error_code, exc.message)
    except Exception as exc:  # noqa: BLE001 - se registra y se propaga al estado del job
        logger.exception("Fallo inesperado en el job %s", job["job_id"])
        store.fail_job(job["job_id"], "INTERNAL_ERROR", f"{type(exc).__name__}: {exc}")
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    store = JobStore(settings.db_path, settings.max_job_log_chars)
    for job_id in store.fail_interrupted_jobs():
        logger.warning("Job %s marcado como WORKER_INTERRUPTED", job_id)

    stop = False

    def _stop(*_: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    logger.info("Worker iniciado; datos en %s", settings.data_dir)
    while not stop:
        if not run_once(store, settings, colmap_pipeline):
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    main()
