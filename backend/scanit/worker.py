"""Worker separado: recoge jobs `QUEUED` del `JobStore` y ejecuta el pipeline.
Ejecutar con `python -m scanit.worker`.

El pipeline real (COLMAP, escala, Open3D, GLB) llega en las Tasks 008-011. Hasta
entonces el pipeline por defecto falla de forma explícita; no simula resultados.
"""

from __future__ import annotations

import logging
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .colmap import ColmapParams, reconstruct
from .config import Settings
from .pipeline_error import PipelineError
from .statuses import ProcessingStatus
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


def colmap_pipeline(ctx: JobContext) -> None:
    """Reconstrucción COLMAP (Task 008). Las etapas posteriores (escala 006c,
    Open3D 009, mediciones 010, GLB 011) aún no existen, así que el job termina
    en `FAILED` explícito tras reconstruir; los artefactos quedan en disco."""
    params = ColmapParams.resolve(ctx.settings, ctx.job["parameters"])
    frames = ctx.store.frame_metadata(ctx.job["scan_id"])
    workspace = ctx.scan_dir / "jobs" / ctx.job["job_id"] / "colmap"
    ctx.set_status(ProcessingStatus.RECONSTRUCTING, "sfm")
    reconstruct(workspace, ctx.scan_dir / "frames", frames, params, ctx.log,
                on_stage=lambda stage: ctx.set_status(ProcessingStatus.RECONSTRUCTING, stage))
    ctx.log(f"Reconstrucción COLMAP completada en {workspace}")
    raise PipelineError(
        "PIPELINE_NOT_IMPLEMENTED",
        "Reconstrucción COLMAP completada; las etapas posteriores (escala 006c, Open3D 009, "
        "mediciones 010, GLB 011) aún no están implementadas.")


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
