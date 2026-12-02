"""`JobStore` sobre SQLite: fuente de verdad del procesamiento local. Cada
operación abre su propia conexión, de modo que API y worker (procesos
distintos) comparten el mismo archivo."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .statuses import (
    ACTIVE_PROCESSING_STATUSES,
    CalibrationStatus,
    ProcessingStatus,
    PublicationStatus,
    ScaleSource,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    scan_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    device_model TEXT NOT NULL,
    ios_version TEXT NOT NULL,
    capture_method TEXT NOT NULL,
    scale_source TEXT NOT NULL,
    calibration_status TEXT NOT NULL,
    publication_status TEXT NOT NULL,
    metric_reference TEXT
);
CREATE TABLE IF NOT EXISTS frames (
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    frame_id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    metadata TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (scan_id, frame_id)
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    processing_status TEXT NOT NULL,
    stage TEXT,
    parameters TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    error_code TEXT,
    error_message TEXT,
    log TEXT NOT NULL DEFAULT '',
    artifacts TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs(processing_status, created_at);
CREATE TABLE IF NOT EXISTS measurements (
    measurement_id TEXT NOT NULL,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    body TEXT NOT NULL,
    PRIMARY KEY (scan_id, measurement_id)
);
CREATE TABLE IF NOT EXISTS measurement_references (
    reference_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    measurement_id TEXT NOT NULL,
    m_real REAL NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS aruco_observations (
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    frame_id TEXT NOT NULL,
    marker_id INTEGER NOT NULL,
    board_id TEXT NOT NULL,
    timestamp REAL NOT NULL,
    corners TEXT NOT NULL,
    reprojection_error_px REAL NOT NULL,
    marker_pixel_size REAL NOT NULL,
    camera_position TEXT NOT NULL,
    marker_world_center TEXT NOT NULL,
    PRIMARY KEY (scan_id, frame_id, marker_id)
);
CREATE TABLE IF NOT EXISTS scale_results (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    job_id TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    job_id TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_deletion_keys (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    public_key BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_deletion_requests (
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    request_id TEXT NOT NULL,
    issued_at INTEGER NOT NULL,
    PRIMARY KEY (scan_id, request_id)
);
CREATE TABLE IF NOT EXISTS reference_checks (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    body TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finish_designs (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    revision INTEGER NOT NULL,
    surfaces TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_edit_keys (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    public_key BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS edit_sessions (
    session_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    token_hash TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS edit_write_requests (
    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
    request_id TEXT NOT NULL,
    issued_at INTEGER NOT NULL,
    PRIMARY KEY (scan_id, request_id)
);
CREATE TABLE IF NOT EXISTS furniture_designs (
    scan_id TEXT PRIMARY KEY REFERENCES scans(scan_id),
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    revision INTEGER NOT NULL,
    objects TEXT NOT NULL
);
"""

_ACTIVE = tuple(s.value for s in ACTIVE_PROCESSING_STATUSES)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobStore:
    def __init__(self, db_path: Path, max_job_log_chars: int = 20000):
        self.db_path = db_path
        self.max_job_log_chars = max_job_log_chars
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # `executescript` confirma por su cuenta, así que no va dentro de `_tx`.
        db = sqlite3.connect(db_path, timeout=30)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            # La Task 012 guardó tokens y URLs en `publications`; la 012b (R2) no guarda
            # ninguno (las URLs prefirmadas se generan bajo demanda). Esa tabla solo pudo
            # existir en bases de desarrollo, sin publicaciones reales, así que se recrea.
            columns = {row[1] for row in db.execute("PRAGMA table_info(publications)")}
            if "model_token" in columns:
                db.execute("DROP TABLE publications")
            db.executescript(SCHEMA)
        finally:
            db.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Transacción de escritura (`BEGIN IMMEDIATE`) con commit/rollback."""
        db = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def ping(self) -> None:
        """Comprueba que la base de datos responde (`GET /health`)."""
        with self._read() as db:
            db.execute("SELECT 1").fetchone()

    # --- Scans -------------------------------------------------------------

    def create_scan(self, device_model: str, ios_version: str, capture_method: str,
                    deletion_public_key: bytes | None = None) -> dict[str, Any]:
        scan_id = f"scan-{uuid.uuid4().hex[:12]}"
        with self._tx() as db:
            db.execute(
                "INSERT INTO scans VALUES (?,?,?,?,?,?,?,?,NULL)",
                (scan_id, utcnow(), device_model, ios_version, capture_method,
                 ScaleSource.UNSCALED.value, CalibrationStatus.PENDING_REFERENCE.value,
                 PublicationStatus.NOT_PUBLISHED.value),
            )
            if deletion_public_key is not None:
                db.execute("INSERT INTO scan_deletion_keys VALUES (?,?)", (scan_id, deletion_public_key))
        return self.get_scan(scan_id)  # type: ignore[return-value]

    def deletion_key(self, scan_id: str) -> bytes | None:
        with self._read() as db:
            row = db.execute("SELECT public_key FROM scan_deletion_keys WHERE scan_id=?", (scan_id,)).fetchone()
        return row[0] if row else None

    def edit_key(self, scan_id: str) -> bytes | None:
        return self.deletion_key(scan_id) or self._legacy_edit_key(scan_id)

    def _legacy_edit_key(self, scan_id: str) -> bytes | None:
        with self._read() as db:
            row = db.execute("SELECT public_key FROM scan_edit_keys WHERE scan_id=?", (scan_id,)).fetchone()
        return row[0] if row else None

    def link_edit_key(self, scan_id: str, public_key: bytes) -> bool:
        with self._tx() as db:
            if db.execute("SELECT 1 FROM scan_deletion_keys WHERE scan_id=?", (scan_id,)).fetchone():
                return False
            return db.execute("INSERT OR IGNORE INTO scan_edit_keys VALUES (?,?)", (scan_id, public_key)).rowcount == 1

    def create_edit_session(self, session_id: str, scan_id: str, token_hash: str, now: int, expires_at: int) -> None:
        with self._tx() as db:
            db.execute("DELETE FROM edit_sessions WHERE expires_at<=?", (now,))
            db.execute("INSERT INTO edit_sessions (session_id,scan_id,token_hash,expires_at) VALUES (?,?,?,?)",
                       (session_id, scan_id, token_hash, expires_at))

    def approve_edit_session(self, scan_id: str, session_id: str, now: int, expires_at: int) -> bool:
        with self._tx() as db:
            return db.execute("UPDATE edit_sessions SET approved=1,expires_at=? WHERE scan_id=? AND session_id=? "
                              "AND approved=0 AND expires_at>?", (expires_at, scan_id, session_id, now)).rowcount == 1

    def get_edit_session(self, scan_id: str, token_hash: str, now: int) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT session_id,approved,expires_at FROM edit_sessions WHERE scan_id=? AND token_hash=? "
                             "AND expires_at>?", (scan_id, token_hash, now)).fetchone()
        return dict(row) if row else None

    def consume_edit_write(self, scan_id: str, request_id: str, issued_at: int, expired_before: int) -> bool:
        with self._tx() as db:
            db.execute("DELETE FROM edit_write_requests WHERE issued_at<?", (expired_before,))
            return db.execute("INSERT OR IGNORE INTO edit_write_requests VALUES (?,?,?)",
                              (scan_id, request_id, issued_at)).rowcount == 1

    def consume_deletion_request(self, scan_id: str, request_id: str, issued_at: int, expired_before: int) -> bool:
        with self._tx() as db:
            db.execute("DELETE FROM scan_deletion_requests WHERE issued_at<?", (expired_before,))
            result = db.execute("INSERT OR IGNORE INTO scan_deletion_requests VALUES (?,?,?)",
                                (scan_id, request_id, issued_at))
            return result.rowcount == 1

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT * FROM scans WHERE scan_id=?", (scan_id,)).fetchone()
        if row is None:
            return None
        scan = dict(row)
        scan["metric_reference"] = json.loads(scan["metric_reference"]) if scan["metric_reference"] else None
        return scan

    def set_metric_reference(self, scan_id: str, reference: dict[str, Any],
                             calibration_status: CalibrationStatus) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE scans SET metric_reference=?, calibration_status=? WHERE scan_id=?",
                (json.dumps(reference), calibration_status.value, scan_id),
            )

    # --- Referencia ArUco (006b) --------------------------------------------

    def save_reference_check(self, scan_id: str, board_id: str, checked_frame_ids: list[str],
                             observations: list[Any], result: dict[str, Any],
                             status: CalibrationStatus) -> None:
        """Sustituye las observaciones de los frames comprobados, guarda el
        resultado y actualiza `calibration_status` en una sola transacción."""
        with self._tx() as db:
            if checked_frame_ids:
                marks = ",".join("?" * len(checked_frame_ids))
                db.execute(f"DELETE FROM aruco_observations WHERE scan_id=? AND frame_id IN ({marks})",
                           (scan_id, *checked_frame_ids))
            db.executemany(
                "INSERT INTO aruco_observations VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(scan_id, o.frame_id, o.marker_id, board_id, o.timestamp, json.dumps(o.corners),
                  o.reprojection_error_px, o.marker_pixel_size, json.dumps(o.camera_position),
                  json.dumps(o.marker_world_center)) for o in observations],
            )
            db.execute("INSERT OR REPLACE INTO reference_checks VALUES (?,?,?)",
                       (scan_id, json.dumps(result), utcnow()))
            db.execute("UPDATE scans SET calibration_status=? WHERE scan_id=?", (status.value, scan_id))

    def get_reference_check(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT body FROM reference_checks WHERE scan_id=?", (scan_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def save_scale_result(self, scan_id: str, job_id: str, result: dict[str, Any],
                          scale_source: ScaleSource, calibration_status: CalibrationStatus) -> None:
        """Guarda la escala del escaneo (una por `scan_id`; se reemplaza al
        reprocesar) y actualiza `scale_source` y `calibration_status`."""
        with self._tx() as db:
            db.execute("INSERT OR REPLACE INTO scale_results VALUES (?,?,?,?)",
                       (scan_id, job_id, json.dumps(result), utcnow()))
            db.execute("UPDATE scans SET scale_source=?, calibration_status=? WHERE scan_id=?",
                       (scale_source.value, calibration_status.value, scan_id))

    def get_scale_result(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT body FROM scale_results WHERE scan_id=?", (scan_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    # --- Publicación en el almacenamiento de objetos (012/012b) -------------------

    def get_publication(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT * FROM publications WHERE scan_id=?", (scan_id,)).fetchone()
        return dict(row) if row else None

    def save_publication(self, scan_id: str, job_id: str, status: PublicationStatus,
                         error: tuple[str, str] | None = None) -> None:
        """Registra el resultado del último intento de publicación y actualiza
        `publication_status` del escaneo. No guarda URLs: las URLs prefirmadas se
        generan bajo demanda y caducan."""
        with self._tx() as db:
            db.execute("INSERT OR REPLACE INTO publications VALUES (?,?,?,?,?,?)",
                       (scan_id, job_id, status.value, error[0] if error else None,
                        error[1] if error else None, utcnow()))
            db.execute("UPDATE scans SET publication_status=? WHERE scan_id=?", (status.value, scan_id))

    def list_aruco_observations(self, scan_id: str) -> list[dict[str, Any]]:
        with self._read() as db:
            rows = db.execute("SELECT * FROM aruco_observations WHERE scan_id=? ORDER BY timestamp, marker_id",
                              (scan_id,))
            return [dict(r) for r in rows]

    # --- Frames ------------------------------------------------------------

    def frame_ids(self, scan_id: str) -> list[str]:
        with self._read() as db:
            rows = db.execute("SELECT frame_id FROM frames WHERE scan_id=? ORDER BY frame_id", (scan_id,))
            return [r["frame_id"] for r in rows]

    def frame_hashes(self, scan_id: str, frame_ids: list[str]) -> dict[str, str]:
        with self._read() as db:
            marks = ",".join("?" * len(frame_ids))
            rows = db.execute(
                f"SELECT frame_id, sha256 FROM frames WHERE scan_id=? AND frame_id IN ({marks})",
                (scan_id, *frame_ids),
            )
            return {r["frame_id"]: r["sha256"] for r in rows}

    def add_frames(self, scan_id: str, rows: list[tuple[str, str, int, dict[str, Any]]]) -> None:
        """`rows`: (frame_id, sha256, size_bytes, metadata). Falla si algún
        `frame_id` ya existe (la API decide antes qué es un reintento)."""
        now = utcnow()
        with self._tx() as db:
            db.executemany(
                "INSERT INTO frames VALUES (?,?,?,?,?,?)",
                [(scan_id, fid, sha, size, json.dumps(meta), now) for fid, sha, size, meta in rows],
            )

    def frame_metadata(self, scan_id: str) -> list[dict[str, Any]]:
        with self._read() as db:
            rows = db.execute("SELECT metadata FROM frames WHERE scan_id=? ORDER BY frame_id", (scan_id,))
            return [json.loads(r["metadata"]) for r in rows]

    # --- Jobs --------------------------------------------------------------

    def has_blocking_job(self, scan_id: str) -> bool:
        """Hay un job activo o completado: el dataset del escaneo ya no cambia."""
        with self._read() as db:
            row = db.execute(
                "SELECT 1 FROM jobs WHERE scan_id=? AND processing_status != ? LIMIT 1",
                (scan_id, ProcessingStatus.FAILED.value),
            ).fetchone()
        return row is not None

    def create_job(self, scan_id: str, parameters: dict[str, Any]) -> dict[str, Any] | None:
        """Crea un job `QUEUED`; `None` si ya hay uno activo o completado."""
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        with self._tx() as db:
            busy = db.execute(
                "SELECT 1 FROM jobs WHERE scan_id=? AND processing_status != ? LIMIT 1",
                (scan_id, ProcessingStatus.FAILED.value),
            ).fetchone()
            if busy:
                return None
            db.execute(
                "INSERT INTO jobs (job_id, scan_id, processing_status, stage, parameters, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (job_id, scan_id, ProcessingStatus.QUEUED.value, "queued", json.dumps(parameters), utcnow()),
            )
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        return self._job(row) if row else None

    def latest_job(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE scan_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1", (scan_id,)
            ).fetchone()
        return self._job(row) if row else None

    def completed_job(self, scan_id: str) -> dict[str, Any] | None:
        with self._read() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE scan_id=? AND processing_status=? ORDER BY rowid DESC LIMIT 1",
                (scan_id, ProcessingStatus.COMPLETED.value),
            ).fetchone()
        return self._job(row) if row else None

    def get_finish_design(self, scan_id: str, job_id: str) -> dict[str, Any]:
        return self._get_edit_design("finish_designs", "surfaces", scan_id, job_id, {})

    def get_furniture_design(self, scan_id: str, job_id: str) -> dict[str, Any]:
        return self._get_edit_design("furniture_designs", "objects", scan_id, job_id, [])

    def _get_edit_design(self, table: str, field: str, scan_id: str, job_id: str, empty: Any) -> dict[str, Any]:
        with self._read() as db:
            row = db.execute(f"SELECT revision, {field} FROM {table} WHERE scan_id=? AND job_id=?",
                             (scan_id, job_id)).fetchone()
        return {"revision": row["revision"], field: json.loads(row[field])} if row else {"revision": 0, field: empty}

    def save_finish_design(self, scan_id: str, job_id: str, revision: int,
                           surfaces: dict[str, Any]) -> int | None:
        return self._save_edit_design("finish_designs", "surfaces", scan_id, job_id, revision, surfaces)

    def save_furniture_design(self, scan_id: str, job_id: str, revision: int, objects: list[dict]) -> int | None:
        return self._save_edit_design("furniture_designs", "objects", scan_id, job_id, revision, objects)

    def _save_edit_design(self, table: str, field: str, scan_id: str, job_id: str, revision: int, data: Any) -> int | None:
        with self._tx() as db:
            job = db.execute("SELECT job_id FROM jobs WHERE scan_id=? AND processing_status=? ORDER BY rowid DESC LIMIT 1",
                             (scan_id, ProcessingStatus.COMPLETED.value)).fetchone()
            if not job or job["job_id"] != job_id:
                return None
            row = db.execute(f"SELECT revision FROM {table} WHERE scan_id=? AND job_id=?",
                             (scan_id, job_id)).fetchone()
            if revision != (row["revision"] if row else 0):
                return None
            next_revision = revision + 1
            db.execute(f"INSERT INTO {table} VALUES (?,?,?,?) ON CONFLICT(scan_id) DO UPDATE SET "
                       f"job_id=excluded.job_id, revision=excluded.revision, {field}=excluded.{field}",
                       (scan_id, job_id, next_revision, json.dumps(data)))
        return next_revision

    def claim_next_job(self) -> dict[str, Any] | None:
        """Toma de forma atómica el job `QUEUED` más antiguo y lo pasa a
        `RECONSTRUCTING`."""
        with self._tx() as db:
            row = db.execute(
                "SELECT job_id FROM jobs WHERE processing_status=? ORDER BY created_at, rowid LIMIT 1",
                (ProcessingStatus.QUEUED.value,),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE jobs SET processing_status=?, stage=?, started_at=? WHERE job_id=?",
                (ProcessingStatus.RECONSTRUCTING.value, "picked_up", utcnow(), row["job_id"]),
            )
            job_id = row["job_id"]
        return self.get_job(job_id)

    def set_job_status(self, job_id: str, status: ProcessingStatus, stage: str | None) -> None:
        with self._tx() as db:
            db.execute("UPDATE jobs SET processing_status=?, stage=? WHERE job_id=?",
                       (status.value, stage, job_id))

    def complete_job(self, job_id: str, artifacts: list[dict[str, Any]]) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE jobs SET processing_status=?, stage=?, finished_at=?, artifacts=? WHERE job_id=?",
                (ProcessingStatus.COMPLETED.value, "completed", utcnow(), json.dumps(artifacts), job_id),
            )

    def fail_job(self, job_id: str, error_code: str, message: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE jobs SET processing_status=?, finished_at=?, error_code=?, error_message=? WHERE job_id=?",
                (ProcessingStatus.FAILED.value, utcnow(), error_code, message, job_id),
            )

    def append_job_log(self, job_id: str, text: str) -> None:
        with self._tx() as db:
            row = db.execute("SELECT log FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            log = (row["log"] + text.rstrip("\n") + "\n")[-self.max_job_log_chars:]
            db.execute("UPDATE jobs SET log=? WHERE job_id=?", (log, job_id))

    def fail_interrupted_jobs(self) -> list[str]:
        """Marca como `FAILED` los jobs que quedaron en un estado activo
        distinto de `QUEUED` (un worker anterior murió). Asume un único worker."""
        active = tuple(s for s in _ACTIVE if s != ProcessingStatus.QUEUED.value)
        marks = ",".join("?" * len(active))
        with self._tx() as db:
            ids = [r["job_id"] for r in db.execute(
                f"SELECT job_id FROM jobs WHERE processing_status IN ({marks})", active)]
            for job_id in ids:
                db.execute(
                    "UPDATE jobs SET processing_status=?, finished_at=?, error_code=?, error_message=? WHERE job_id=?",
                    (ProcessingStatus.FAILED.value, utcnow(), "WORKER_INTERRUPTED",
                     "El worker se detuvo antes de terminar el job.", job_id),
                )
        return ids

    @staticmethod
    def _job(row: sqlite3.Row) -> dict[str, Any]:
        job = dict(row)
        job["parameters"] = json.loads(job["parameters"])
        job["artifacts"] = json.loads(job["artifacts"])
        job["error"] = (
            {"error_code": job["error_code"], "message": job["error_message"]} if job["error_code"] else None
        )
        return job

    # --- Mediciones --------------------------------------------------------

    def replace_measurements(self, scan_id: str, measurements: list[dict[str, Any]]) -> None:
        """Sustituye las mediciones del escaneo (al reprocesar). Las referencias
        `m_real` no se tocan: siguen asociadas por `measurement_id`."""
        with self._tx() as db:
            db.execute("DELETE FROM measurements WHERE scan_id=?", (scan_id,))
            db.executemany("INSERT INTO measurements VALUES (?,?,?)",
                           [(m["measurement_id"], scan_id, json.dumps(m)) for m in measurements])

    def list_measurements(self, scan_id: str) -> list[dict[str, Any]]:
        with self._read() as db:
            rows = db.execute("SELECT body FROM measurements WHERE scan_id=? ORDER BY measurement_id", (scan_id,))
            return [json.loads(r["body"]) for r in rows]

    def add_measurement_reference(self, scan_id: str, measurement_id: str, m_real: float,
                                  note: str | None) -> dict[str, Any]:
        reference_id = f"ref-{uuid.uuid4().hex[:12]}"
        created_at = utcnow()
        with self._tx() as db:
            db.execute(
                "INSERT INTO measurement_references VALUES (?,?,?,?,?,?)",
                (reference_id, scan_id, measurement_id, m_real, note, created_at),
            )
        return {"reference_id": reference_id, "measurement_id": measurement_id, "m_real": m_real,
                "note": note, "created_at": created_at}

    def list_measurement_references(self, scan_id: str) -> list[dict[str, Any]]:
        with self._read() as db:
            rows = db.execute(
                "SELECT reference_id, measurement_id, m_real, note, created_at "
                "FROM measurement_references WHERE scan_id=? ORDER BY created_at, rowid", (scan_id,))
            return [dict(r) for r in rows]
