"""Aplicación FastAPI. Lanzar con:
`uvicorn scanit.app:create_app --factory --host <IP de la red local> --port 8000`
(nunca exponer a Internet)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from . import aruco, aruco_sheet, reference_check
from .colmap import validate_job_parameters
from .config import Settings
from .deletion import authorize_deletion, parse_public_key
from .edit_auth import approve_session, browser_session, require_edit_permission, start_session
from .errors import ApiError, bad_request, conflict, install_error_handlers, not_found
from .measurements import apply_references
from .publication import (PublicationError, StorageBackend, current_artifacts, delete_publication, refresh_result, storage_from_settings,
                          with_presigned_urls)
from .schemas import (
    FrameBatchMetadata,
    FrameBatchResponse,
    EditApproval,
    FinishDesign,
    FinishDesignUpdate,
    FurnitureDesign,
    FurnitureDesignUpdate,
    JobResponse,
    MeasurementReference,
    MeasurementReferenceCreate,
    MeasurementsResponse,
    MetricReferenceRequest,
    ModelsResponse,
    ProcessRequest,
    PublicationDeleteProof,
    ReferenceCheckRequest,
    ReferenceCheckResponse,
    ScanCreate,
    ScanResponse,
)
from .statuses import (
    CalibrationStatus,
    PublicationStatus,
    ReferenceDecision,
    ScaleSource,
    derive_metric_status,
)
from .store import JobStore

logger = logging.getLogger("scanit.api")
JPEG_MAGIC = b"\xff\xd8\xff"


def _store(request: Request) -> JobStore:
    return request.app.state.store


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _scan_or_404(store: JobStore, scan_id: str) -> dict[str, Any]:
    scan = store.get_scan(scan_id)
    if scan is None:
        raise not_found("SCAN_NOT_FOUND", f"No existe el escaneo '{scan_id}'.")
    return scan


def _require_open(store: JobStore, scan_id: str) -> None:
    if store.has_blocking_job(scan_id):
        raise conflict("SCAN_LOCKED", "El escaneo ya tiene un job activo o completado; sus datos no pueden cambiar.")


def _scan_response(store: JobStore, scan: dict[str, Any]) -> ScanResponse:
    scan_id = scan["scan_id"]
    job = store.latest_job(scan_id)
    frame_ids = store.frame_ids(scan_id)
    return ScanResponse(
        scan_id=scan_id,
        created_at=scan["created_at"],
        device_model=scan["device_model"],
        ios_version=scan["ios_version"],
        capture_method=scan["capture_method"],
        scale_source=scan["scale_source"],
        calibration_status=scan["calibration_status"],
        processing_status=job["processing_status"] if job else None,
        publication_status=scan["publication_status"],
        metric_status=derive_metric_status(
            ScaleSource(scan["scale_source"]), CalibrationStatus(scan["calibration_status"])),
        metric_reference=scan["metric_reference"],
        frame_count=len(frame_ids),
        received_frame_ids=frame_ids,
        latest_job=(
            {"job_id": job["job_id"], "processing_status": job["processing_status"]} if job else None
        ),
    )


def _job_response(job: dict[str, Any]) -> JobResponse:
    return JobResponse.model_validate({k: job[k] for k in JobResponse.model_fields})


router = APIRouter()


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    """Comprobación de conectividad para la app ("Probar conexión"). No toca el disco
    ni R2: solo confirma que la API responde. Con la base de datos inaccesible, lanza
    el error 500 explícito en vez de responder `ok`."""
    _store(request).ping()
    return {"status": "ok", "service": "scanit-api", "version": request.app.version}


@router.get("/calibration-board/sheet.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def calibration_board_sheet(
    request: Request,
    marker_side_m: Annotated[float | None, Query(gt=0, allow_inf_nan=False,
                                                 description="Lado del cuadrado negro, en metros")] = None,
    paper: Annotated[Literal["letter", "a4"] | None, Query(description="Tamaño de papel")] = None,
) -> Response:
    """Hoja imprimible de la ScanIt Calibration Board (un marcador por página, a tamaño
    real). No depende de ningún escaneo: la definición de la board es reutilizable; la
    escala no (spec 03)."""
    settings = _settings(request)
    sheet = aruco_sheet.SheetRequest.from_settings(settings, marker_side_m, paper)
    try:
        pdf = aruco_sheet.build_sheet(sheet, settings)
    except aruco_sheet.SheetError as exc:
        raise bad_request(exc.error_code, exc.message, exc.details) from exc
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{aruco_sheet.sheet_filename(sheet)}"',
        "Cache-Control": "no-store",
    })


@router.post("/scans", response_model=ScanResponse, status_code=201)
def create_scan(body: ScanCreate, request: Request) -> ScanResponse:
    store = _store(request)
    key = parse_public_key(body.deletion_public_key) if body.deletion_public_key is not None else None
    scan = store.create_scan(body.device_model, body.ios_version, body.capture_method.value, key)
    logger.info("Escaneo creado: %s", scan["scan_id"])
    return _scan_response(store, scan)


@router.get("/scans/{scan_id}", response_model=ScanResponse)
def get_scan(scan_id: str, request: Request) -> ScanResponse:
    store = _store(request)
    return _scan_response(store, _scan_or_404(store, scan_id))


@router.post("/scans/{scan_id}/frames", response_model=FrameBatchResponse)
def upload_frames(
    scan_id: str,
    request: Request,
    metadata: str = Form(description="JSON {'frames': [...]} con los metadatos de cada frame del lote"),
    files: list[UploadFile] = File(description="JPEG de cada frame, nombrados '<frame_id>.jpg'"),
) -> FrameBatchResponse:
    """Lote de frames. Idempotente: reenviar un frame idéntico lo devuelve en
    `already_received`; reenviar el mismo `frame_id` con otro contenido es un
    conflicto. El lote se valida completo antes de escribir nada."""
    store, settings = _store(request), _settings(request)
    _scan_or_404(store, scan_id)
    _require_open(store, scan_id)

    try:
        batch = FrameBatchMetadata.model_validate_json(metadata)
    except ValidationError as exc:
        raise bad_request("INVALID_FRAME_METADATA", "Metadatos de frames inválidos.",
                          [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]) from exc
    if len(batch.frames) > settings.max_frames_per_batch:
        raise bad_request("BATCH_TOO_LARGE",
                          f"Un lote admite como máximo {settings.max_frames_per_batch} frames.")
    ids = [f.frame_id for f in batch.frames]
    if len(set(ids)) != len(ids):
        raise bad_request("DUPLICATE_FRAME_IN_BATCH", "El lote repite frame_id.")

    uploads = {(u.filename or ""): u for u in files}
    expected = {f"{fid}.jpg" for fid in ids}
    if len(uploads) != len(files) or set(uploads) != expected:
        raise bad_request("FRAME_FILES_MISMATCH",
                          "Los archivos del lote deben corresponder uno a uno con los frames de los metadatos.",
                          {"missing": sorted(expected - set(uploads)), "unexpected": sorted(set(uploads) - expected)})

    payloads: dict[str, tuple[bytes, str]] = {}
    for fid in ids:
        data = uploads[f"{fid}.jpg"].file.read(settings.max_frame_bytes + 1)
        if len(data) > settings.max_frame_bytes:
            raise bad_request("FRAME_TOO_LARGE", f"El frame '{fid}' supera {settings.max_frame_bytes} bytes.")
        if not data.startswith(JPEG_MAGIC):
            raise bad_request("INVALID_IMAGE", f"El frame '{fid}' no es un JPEG.")
        payloads[fid] = (data, hashlib.sha256(data).hexdigest())

    existing = store.frame_hashes(scan_id, ids)
    conflicts = [fid for fid, sha in existing.items() if sha != payloads[fid][1]]
    if conflicts:
        raise conflict("FRAME_CONFLICT", "Frames ya recibidos con contenido distinto.", {"frame_ids": conflicts})

    new = [f for f in batch.frames if f.frame_id not in existing]
    frames_dir = settings.scan_dir(scan_id) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for f in new:
        data, _ = payloads[f.frame_id]
        target = frames_dir / f"{f.frame_id}.jpg"
        tmp = target.with_suffix(".jpg.part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    store.add_frames(
        scan_id,
        [(f.frame_id, payloads[f.frame_id][1], len(payloads[f.frame_id][0]), f.model_dump(mode="json"))
         for f in new],
    )
    logger.info("Escaneo %s: %d frames nuevos, %d ya recibidos", scan_id, len(new), len(existing))
    return FrameBatchResponse(
        scan_id=scan_id,
        accepted=[f.frame_id for f in new],
        already_received=[fid for fid in ids if fid in existing],
        frame_count=len(store.frame_ids(scan_id)),
    )


@router.put("/scans/{scan_id}/metric-reference", response_model=ScanResponse)
def put_metric_reference(scan_id: str, body: MetricReferenceRequest, request: Request) -> ScanResponse:
    """Registra la decisión del usuario. No cambia la escala: la detección y
    la validación son de las Tasks 006b/006c."""
    store, settings = _store(request), _settings(request)
    scan = _scan_or_404(store, scan_id)
    _require_open(store, scan_id)

    if body.decision == ReferenceDecision.DEFER_REFERENCE:
        if body.board or body.known_dimensions:
            raise bad_request("INVALID_METRIC_REFERENCE", "'defer_reference' no admite board ni known_dimensions.")
        status = CalibrationStatus.UNCALIBRATED
    else:
        if not body.board or not body.known_dimensions:
            raise bad_request("INVALID_METRIC_REFERENCE", "'use_reference' requiere board y known_dimensions.")
        if body.board.dictionary not in settings.allowed_aruco_dictionaries:
            raise bad_request("UNSUPPORTED_ARUCO_DICTIONARY", "Diccionario ArUco no admitido.",
                              {"allowed": list(settings.allowed_aruco_dictionaries)})
        d = body.known_dimensions
        if not settings.min_marker_side_m <= d.printed_marker_side_m <= settings.max_marker_side_m:
            raise bad_request("MARKER_SIDE_OUT_OF_RANGE", "Lado del marcador fuera de rango.",
                              {"min_m": settings.min_marker_side_m, "max_m": settings.max_marker_side_m})
        if not settings.min_marker_separation_m <= d.marker_separation_m <= settings.max_marker_separation_m:
            raise bad_request("MARKER_SEPARATION_OUT_OF_RANGE", "Separación entre marcadores fuera de rango.",
                              {"min_m": settings.min_marker_separation_m, "max_m": settings.max_marker_separation_m})
        status = CalibrationStatus.PENDING_REFERENCE  # hasta detectar y validar (006b/006c)

    store.set_metric_reference(scan_id, body.model_dump(mode="json"), status)
    return _scan_response(store, _scan_or_404(store, scan_id))


@router.post("/scans/{scan_id}/metric-reference/check", response_model=ReferenceCheckResponse)
def check_metric_reference(scan_id: str, request: Request,
                           body: ReferenceCheckRequest | None = None) -> ReferenceCheckResponse:
    """Detecta ArUco en un subconjunto de frames y responde si la referencia
    basta para cerrar el escaneo. No cambia `scale_source` (Task 006c). Si la
    evidencia no es suficiente deja `calibration_status=UNCALIBRATED`; si lo
    es, `REFERENCE_DETECTED`. Se puede repetir tras subir más frames."""
    store, settings = _store(request), _settings(request)
    scan = _scan_or_404(store, scan_id)
    _require_open(store, scan_id)
    reference = scan["metric_reference"]
    if not reference or reference["decision"] != ReferenceDecision.USE_REFERENCE.value:
        raise conflict("METRIC_REFERENCE_NOT_ENABLED",
                       "Registra 'use_reference' con la board y sus dimensiones antes de comprobar.")

    frames = {f["frame_id"]: f for f in store.frame_metadata(scan_id)}
    if not frames:
        raise conflict("NO_FRAMES_UPLOADED", "Sube frames antes de comprobar la referencia.")
    requested = body.frame_ids if body and body.frame_ids else None
    if requested is not None:
        unknown = sorted(set(requested) - set(frames))
        if unknown:
            raise bad_request("UNKNOWN_FRAME_IDS", "Frames no recibidos.", {"frame_ids": unknown})
        if len(set(requested)) > settings.check_max_frames:
            raise bad_request("TOO_MANY_FRAMES_TO_CHECK",
                              f"Se admiten como máximo {settings.check_max_frames} frames por comprobación.")
        chosen = sorted(set(requested), key=lambda i: frames[i]["timestamp"])
    else:
        ordered = sorted(frames, key=lambda i: frames[i]["timestamp"])
        step = max(1, -(-len(ordered) // settings.check_max_frames))
        chosen = ordered[::step][: settings.check_max_frames]

    board, dims = reference["board"], reference["known_dimensions"]
    required = board["marker_ids"][:2]  # el par cuya separación registra el usuario
    detector = aruco.make_detector(board["dictionary"])
    observations: list[aruco.Observation] = []
    unexpected: set[int] = set()
    ambiguous: set[int] = set()
    low_quality = 0
    try:
        for frame_id in chosen:
            found = aruco.detect_frame(
                detector, settings.scan_dir(scan_id) / "frames" / f"{frame_id}.jpg", frames[frame_id],
                set(required), dims["printed_marker_side_m"], settings.min_marker_pixels,
                settings.max_reprojection_error_px)
            observations += found.observations
            unexpected |= found.unexpected_marker_ids
            ambiguous |= found.ambiguous_ids
            low_quality += found.low_quality
    except aruco.ArucoError as exc:
        raise ApiError(500, exc.error_code, exc.message) from exc

    result = reference_check.evaluate(
        observations, required, dims["marker_separation_m"], len(chosen),
        {"unexpected_marker_ids": sorted(unexpected), "ambiguous_marker_ids": sorted(ambiguous),
         "low_quality_detections": low_quality},
        settings)
    status = CalibrationStatus.REFERENCE_DETECTED if result["sufficient"] else CalibrationStatus.UNCALIBRATED
    store.save_reference_check(scan_id, board["board_id"], chosen, observations, result, status)
    logger.info("Escaneo %s: comprobación de referencia suficiente=%s", scan_id, result["sufficient"])

    scale = ScaleSource(scan["scale_source"])
    return ReferenceCheckResponse(
        scan_id=scan_id, calibration_status=status, scale_source=scale,
        metric_status=derive_metric_status(scale, status), **result)


@router.post("/scans/{scan_id}/process", response_model=JobResponse, status_code=202)
def process_scan(scan_id: str, request: Request, body: ProcessRequest | None = None) -> JobResponse:
    """Crea un job `QUEUED` y responde de inmediato; lo recoge el worker."""
    store, settings = _store(request), _settings(request)
    scan = _scan_or_404(store, scan_id)
    if scan["metric_reference"] is None:
        raise conflict("METRIC_REFERENCE_NOT_SET",
                       "Registra la decisión de referencia métrica (usar o posponer) antes de procesar.")
    count = len(store.frame_ids(scan_id))
    if count < settings.min_process_frames:
        raise conflict("INSUFFICIENT_FRAMES", "Faltan frames para procesar.",
                       {"frame_count": count, "min_frames": settings.min_process_frames})
    parameters = (body or ProcessRequest()).parameters
    try:
        validate_job_parameters(parameters)
    except ValueError as exc:
        raise bad_request("INVALID_JOB_PARAMETERS", str(exc)) from exc
    job = store.create_job(scan_id, parameters)
    if job is None:
        raise conflict("JOB_ALREADY_EXISTS", "El escaneo ya tiene un job activo o completado.")
    logger.info("Job %s creado para %s", job["job_id"], scan_id)
    return _job_response(job)


@router.get("/scans/{scan_id}/jobs/{job_id}", response_model=JobResponse)
def get_job(scan_id: str, job_id: str, request: Request) -> JobResponse:
    store = _store(request)
    _scan_or_404(store, scan_id)
    job = store.get_job(job_id)
    if job is None or job["scan_id"] != scan_id:
        raise not_found("JOB_NOT_FOUND", f"No existe el job '{job_id}' en el escaneo '{scan_id}'.")
    return _job_response(job)


def _measurements_response(store: JobStore, scan: dict[str, Any]) -> MeasurementsResponse:
    scale = ScaleSource(scan["scale_source"])
    calibration = CalibrationStatus(scan["calibration_status"])
    references = store.list_measurement_references(scan["scan_id"])
    return MeasurementsResponse(
        scan_id=scan["scan_id"],
        scale_source=scale,
        calibration_status=calibration,
        metric_status=derive_metric_status(scale, calibration),
        measurements=apply_references(store.list_measurements(scan["scan_id"]), references),
        references=references,
    )


@router.get("/scans/{scan_id}/measurements", response_model=MeasurementsResponse)
def get_measurements(scan_id: str, request: Request) -> MeasurementsResponse:
    store = _store(request)
    return _measurements_response(store, _scan_or_404(store, scan_id))


@router.post("/scans/{scan_id}/measurement-references", response_model=MeasurementReference, status_code=201)
def add_measurement_reference(scan_id: str, body: MeasurementReferenceCreate, request: Request,
                              background: BackgroundTasks) -> MeasurementReference:
    """Registra `m_real`. El error se calcula al leer `GET /measurements`. Si el
    escaneo ya tiene un job completado, `result.json` se regenera en segundo plano
    y, si está publicado, se vuelve a subir (Tasks 012/012b); la respuesta no espera."""
    store = _store(request)
    _scan_or_404(store, scan_id)
    reference = MeasurementReference(**store.add_measurement_reference(
        scan_id, body.measurement_id, body.m_real, body.note))
    background.add_task(refresh_result, store, _settings(request), scan_id, request.app.state.storage)
    return reference


@router.post("/scans/{scan_id}/measurements/reference", response_model=MeasurementsResponse, status_code=201,
             dependencies=[Depends(require_edit_permission)])
def save_viewer_measurement_reference(scan_id: str, body: MeasurementReferenceCreate, request: Request,
                                      background: BackgroundTasks) -> MeasurementsResponse:
    """El visor registra una referencia física para una cota ya calculada."""
    store = _store(request)
    scan = _scan_or_404(store, scan_id)
    if not any(m["measurement_id"] == body.measurement_id for m in store.list_measurements(scan_id)):
        raise not_found("MEASUREMENT_NOT_FOUND", "No existe esa medición en el escaneo.")
    add_measurement_reference(scan_id, body, request, background)
    return _measurements_response(store, scan)


@router.delete("/scans/{scan_id}/publication")
def remove_publication(scan_id: str, proof: PublicationDeleteProof, request: Request) -> dict[str, PublicationStatus]:
    store, settings = _store(request), _settings(request)
    _scan_or_404(store, scan_id)
    authorize_deletion(store, scan_id, proof, settings.deletion_proof_lifetime_seconds)
    job = store.completed_job(scan_id)
    if job is None:
        raise conflict("MODEL_NOT_READY", "El escaneo aún no tiene un job completado.")
    storage = request.app.state.storage
    if storage is None:
        raise ApiError(503, "STORAGE_NOT_CONFIGURED", "Este backend no tiene Cloudflare R2 configurado.")
    try:
        delete_publication(store, settings, scan_id, job["job_id"], storage)
    except PublicationError as exc:
        raise ApiError(502, exc.error_code, exc.message) from exc
    return {"publication_status": PublicationStatus.NOT_PUBLISHED}


@router.get("/scans/{scan_id}/models", response_model=ModelsResponse)
def get_models(scan_id: str, request: Request) -> ModelsResponse:
    """Artefactos del job, identificados por `storage_key`. Si el escaneo está
    publicado, cada artefacto lleva una URL prefirmada de solo lectura generada
    **en esta petición** (`url`, `url_expires_at`): caducan, no se almacenan y no
    se registran. Así obtiene el visor acceso al bucket privado."""
    store, settings = _store(request), _settings(request)
    scan = _scan_or_404(store, scan_id)
    job = store.completed_job(scan_id)
    if job is None:
        raise not_found("MODEL_NOT_READY", "El escaneo todavía no tiene un job completado.")
    artifacts = current_artifacts(store, settings, scan_id, job)
    status = PublicationStatus(scan["publication_status"])
    if status == PublicationStatus.PUBLISHED:
        storage = request.app.state.storage
        if storage is None:
            raise ApiError(503, "STORAGE_NOT_CONFIGURED",
                           "El escaneo está publicado, pero este backend no tiene R2 configurado para firmar URLs.")
        artifacts = with_presigned_urls(artifacts, storage, settings.presigned_url_ttl_seconds)
    publication = store.get_publication(scan_id)
    error = publication and publication["error_code"] and {
        "error_code": publication["error_code"], "message": publication["error_message"]}
    return ModelsResponse(scan_id=scan_id, created_at=scan["created_at"], publication_status=status, job_id=job["job_id"],
                          artifacts=artifacts, publication_error=error or None,
                          finish_design=FinishDesign.model_validate(store.get_finish_design(scan_id, job["job_id"])),
                          furniture_design=FurnitureDesign.model_validate(store.get_furniture_design(scan_id, job["job_id"])))


@router.post("/scans/{scan_id}/edit-sessions")
def create_edit_session(scan_id: str, request: Request, response: Response) -> dict[str, Any]:
    _scan_or_404(_store(request), scan_id)
    response.headers["Cache-Control"] = "no-store"
    return start_session(scan_id, request)


@router.get("/scans/{scan_id}/edit-sessions/{session_id}")
def edit_session_status(scan_id: str, session_id: str, request: Request, response: Response) -> dict[str, Any]:
    session = browser_session(scan_id, request)
    if session_id != session["session_id"]:
        raise not_found("EDIT_SESSION_NOT_FOUND", "La sesión de edición no existe.")
    response.headers["Cache-Control"] = "no-store"
    return {"approved": bool(session["approved"]), "expires_at": session["expires_at"]}


@router.post("/scans/{scan_id}/edit-sessions/{session_id}/approve", status_code=204)
def confirm_edit_session(scan_id: str, session_id: str, body: EditApproval, request: Request) -> Response:
    approve_session(scan_id, session_id, body.signature, request)
    return Response(status_code=204)


def _editable_geometry(scan_id: str, job_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    _scan_or_404(store, scan_id)
    job = store.completed_job(scan_id)
    if job is None:
        raise not_found("MODEL_NOT_READY", "El escaneo todavía no tiene un modelo procesado.")
    if job["job_id"] != job_id:
        raise conflict("FINISH_DESIGN_CONFLICT", "El modelo cambió. Recárgalo para consultar el diseño actual.")
    if job["parameters"].get("model_mode") not in {"structure", "both"}:
        raise conflict("STRUCTURE_NOT_AVAILABLE", "El escaneo no tiene una capa de Estructura.")
    path = _settings(request).scan_dir(scan_id) / "jobs" / job_id / "output" / "result.json"
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return result["spatial_result"]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise conflict("FINISH_GEOMETRY_UNAVAILABLE", "No se pudieron leer las superficies del escaneo.") from exc


@router.put("/scans/{scan_id}/finishes", response_model=FinishDesign, dependencies=[Depends(require_edit_permission)])
def save_finishes(scan_id: str, body: FinishDesignUpdate, request: Request) -> FinishDesign:
    geometry = _editable_geometry(scan_id, body.job_id, request)
    supported = {surface["id"] for surface in geometry["surfaces"]}
    unknown = body.surfaces.keys() - supported
    if unknown:
        raise bad_request("UNKNOWN_FINISH_SURFACE", f"El escaneo no contiene estas superficies: {', '.join(sorted(unknown))}.")
    surfaces = {sid: finish.model_dump() for sid, finish in body.surfaces.items() if finish.texture or finish.color}
    revision = _store(request).save_finish_design(scan_id, body.job_id, body.revision, surfaces)
    if revision is None:
        raise conflict("FINISH_DESIGN_CONFLICT", "Otro visor guardó cambios. Recarga el escaneo para consultar el diseño actual.")
    return FinishDesign(revision=revision, surfaces=surfaces)


def _in_floor(x: float, z: float, polygon: list) -> bool:
    inside = False
    for (x1, _, z1), (x2, _, z2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (z1 > z) != (z2 > z) and x < (x2 - x1) * (z - z1) / (z2 - z1) + x1:
            inside = not inside
    return inside


@router.put("/scans/{scan_id}/furniture", response_model=FurnitureDesign, dependencies=[Depends(require_edit_permission)])
def save_furniture(scan_id: str, body: FurnitureDesignUpdate, request: Request) -> FurnitureDesign:
    geometry = _editable_geometry(scan_id, body.job_id, request)
    floor = next((surface["vertices"] for surface in geometry["surfaces"] if surface.get("kind") == "floor"), [])
    if geometry.get("coordinate_system", {}).get("unit") != "m" or len(floor) < 3:
        raise conflict("METRIC_FLOOR_REQUIRED", "Colocar muebles requiere un suelo con escala métrica.")
    settings = _settings(request)
    if len(body.objects) > settings.furniture_max_items or len({item.item_id for item in body.objects}) != len(body.objects):
        raise bad_request("INVALID_FURNITURE_LAYOUT", "Hay demasiados muebles o hay identificadores repetidos.")
    for item in body.objects:
        if not _in_floor(item.x, item.z, floor):
            raise bad_request("FURNITURE_OUTSIDE_FLOOR", "Coloca el punto de apoyo de los muebles dentro del piso.")
        if max(item.width_m, item.depth_m, item.height_m) > settings.furniture_max_dimension_m:
            raise bad_request("FURNITURE_SIZE_LIMIT", f"Las dimensiones no pueden superar {settings.furniture_max_dimension_m:g} m.")
    revision = _store(request).save_furniture_design(scan_id, body.job_id, body.revision,
                                                   [item.model_dump() for item in body.objects])
    if revision is None:
        raise conflict("FURNITURE_DESIGN_CONFLICT", "Otro visor guardó una distribución. Recarga el escaneo para consultarla.")
    return FurnitureDesign(revision=revision, objects=body.objects)


class ViewerCORS:
    """Limita las escrituras del visor a las rutas de edición habilitadas."""

    def __init__(self, app, *, origins, max_age):
        options = {"allow_origins": list(origins), "allow_credentials": False, "max_age": max_age}
        self.read = CORSMiddleware(app, **options, allow_methods=["GET"])
        self.finish = CORSMiddleware(app, **options, allow_methods=["GET", "PUT"], allow_headers=["Authorization", "Content-Type"])
        self.edit = CORSMiddleware(app, **options, allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])

    async def __call__(self, scope, receive, send):
        middleware = self.read
        if scope["type"] == "http":
            path = scope["path"]
            if re.fullmatch(r"/scans/[A-Za-z0-9_-]{1,64}/(finishes|furniture)", path):
                middleware = self.finish
            elif re.fullmatch(r"/scans/[A-Za-z0-9_-]{1,64}/(edit-sessions(/[0-9a-f]{32})?|measurements/reference)", path):
                middleware = self.edit
        await middleware(scope, receive, send)


def create_app(settings: Settings | None = None, storage: StorageBackend | None = None) -> FastAPI:
    """`storage` permite inyectar un almacenamiento (pruebas); por defecto se crea
    el de R2 si hay variables `SCANIT_R2_*`, y la configuración incorrecta falla
    al arrancar."""
    settings = settings or Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = FastAPI(title="ScanIt API", version="0.1.0")
    app.state.settings = settings
    app.state.storage = storage if storage is not None else storage_from_settings(settings)
    app.state.store = JobStore(settings.db_path, settings.max_job_log_chars)
    install_error_handlers(app)
    if settings.viewer_origins:
        # Acceso del navegador desde los orígenes configurados, sin comodines ni credenciales.
        if any("*" in origin for origin in settings.viewer_origins):
            raise ValueError("SCANIT_VIEWER_ORIGINS no admite comodines.")
        app.add_middleware(ViewerCORS, origins=settings.viewer_origins, max_age=settings.cors_max_age_seconds)
    app.include_router(router)
    return app
