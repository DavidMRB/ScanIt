"""Prueba de posesión para retirar los artefactos R2 de un escaneo."""
from __future__ import annotations

import base64
import binascii
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .errors import ApiError, bad_request
from .schemas import PublicationDeleteProof
from .store import JobStore


def parse_public_key(value: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
        if len(key) == 32:
            return key
    except (ValueError, binascii.Error):
        pass
    raise bad_request("INVALID_DELETION_PUBLIC_KEY", "La clave pública de borrado no es válida.")


def authorize_deletion(store: JobStore, scan_id: str, proof: PublicationDeleteProof, lifetime: int) -> None:
    key = store.deletion_key(scan_id)
    if key is None:
        raise ApiError(403, "DELETION_UNAVAILABLE", "Este escaneo no tiene un dispositivo de origen registrado.")
    now = int(time.time())
    if abs(now - proof.issued_at) > lifetime:
        raise ApiError(403, "DELETION_PROOF_EXPIRED", "La autorización caducó. Confirma el borrado de nuevo.")
    message = f"scanit-delete-r2-v1\n{scan_id}\n{proof.request_id}\n{proof.issued_at}".encode("utf-8")
    try:
        signature = base64.b64decode(proof.signature, validate=True)
        Ed25519PublicKey.from_public_bytes(key).verify(signature, message)
    except (InvalidSignature, ValueError, binascii.Error) as exc:
        raise ApiError(403, "DELETION_NOT_AUTHORIZED", "Solo el dispositivo de origen puede borrar este modelo.") from exc
    if not store.consume_deletion_request(scan_id, proof.request_id, proof.issued_at, now - lifetime):
        raise ApiError(409, "DELETION_PROOF_USED", "La autorización ya se usó. Confirma el borrado de nuevo.")
