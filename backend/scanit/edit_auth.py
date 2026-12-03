"""Autorización local de edición por escaneo, sin cuentas."""
from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import re
import secrets
import time

import cv2
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Request

from .config import Settings
from .deletion import parse_public_key
from .errors import ApiError
from .store import JobStore

SESSION_ID = re.compile(r"^[0-9a-f]{32}$")


def _owner_key(store: JobStore, scan_id: str) -> bytes:
    key = store.edit_key(scan_id)
    if key is None:
        raise ApiError(403, "EDIT_OWNER_UNREGISTERED", "Este escaneo aún no tiene un iPhone autorizado para editar.")
    return key


def _verify(key: bytes, signature: str, message: str) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(signature, validate=True), message.encode())
    except (InvalidSignature, ValueError) as exc:
        raise ApiError(403, "EDIT_WRONG_DEVICE", "Solo el iPhone autorizado puede aprobar este cambio.") from exc


def _require_web_transport(request: Request) -> None:
    if request.url.scheme == "https":
        return
    try:
        if ipaddress.ip_address(request.client.host if request.client else "").is_loopback:
            return
    except ValueError:
        pass
    raise ApiError(403, "EDIT_TRANSPORT_REQUIRED", "Abre el visor web desde el equipo del backend o usa HTTPS para editar.")


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def start_session(scan_id: str, request: Request) -> dict:
    _require_web_transport(request)
    store, settings = request.app.state.store, request.app.state.settings
    _owner_key(store, scan_id)
    session_id, token = secrets.token_hex(16), secrets.token_urlsafe(32)
    now = int(time.time())
    expires = now + settings.edit_challenge_lifetime_seconds
    qr = cv2.QRCodeEncoder_create().encode(f"scanit-edit-v1:{scan_id}:{session_id}")
    qr = cv2.copyMakeBorder(qr, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    ok, png = cv2.imencode(".png", cv2.resize(qr, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST))
    if not ok:
        raise ApiError(500, "EDIT_QR_FAILED", "No se pudo generar el código QR.")
    store.create_edit_session(session_id, scan_id, _hash(token.encode()), now, expires)
    return {"session_id": session_id, "token": token, "expires_at": expires,
            "qr_png": base64.b64encode(png.tobytes()).decode()}


def browser_session(scan_id: str, request: Request) -> dict:
    _require_web_transport(request)
    header = request.headers.get("Authorization", "")
    if not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", header):
        raise ApiError(403, "EDIT_AUTHORIZATION_REQUIRED", "Autoriza la edición con el iPhone de origen.")
    session = request.app.state.store.get_edit_session(scan_id, _hash(header[7:].encode()), int(time.time()))
    if not session:
        raise ApiError(403, "EDIT_SESSION_EXPIRED", "La autorización caducó. Solicita otro código QR.")
    return session


def approve_session(scan_id: str, session_id: str, signature: str, request: Request) -> None:
    if not SESSION_ID.fullmatch(session_id):
        raise ApiError(400, "INVALID_EDIT_SESSION", "Código de edición inválido.")
    store, settings = request.app.state.store, request.app.state.settings
    _verify(_owner_key(store, scan_id), signature, f"scanit-edit-v1\n{scan_id}\n{session_id}")
    now = int(time.time())
    if not store.approve_edit_session(scan_id, session_id, now, now + settings.edit_session_lifetime_seconds):
        raise ApiError(409, "EDIT_CHALLENGE_INACTIVE", "El código ya se usó o caducó. Solicita otro.")


async def require_edit_permission(scan_id: str, request: Request) -> None:
    signature = request.headers.get("X-ScanIt-Edit-Signature")
    if signature is None:
        if not browser_session(scan_id, request)["approved"]:
            raise ApiError(403, "EDIT_APPROVAL_PENDING", "Confirma la edición en el iPhone de origen.")
        return

    nonce = request.headers.get("X-ScanIt-Edit-Nonce", "")
    time_header = request.headers.get("X-ScanIt-Edit-Time", "")
    if not SESSION_ID.fullmatch(nonce) or not re.fullmatch(r"[0-9]{1,11}", time_header) or len(signature) != 88:
        raise ApiError(403, "EDIT_PROOF_INVALID", "La confirmación del iPhone no es válida.")
    store, settings = request.app.state.store, request.app.state.settings
    now, issued_at = int(time.time()), int(time_header)
    lifetime = settings.edit_write_proof_lifetime_seconds
    if abs(now - issued_at) >= lifetime:
        raise ApiError(403, "EDIT_PROOF_EXPIRED", "La confirmación caducó. Vuelve a confirmar el guardado.")
    digest = _hash(await request.body())
    path = request.url.path
    _verify(_owner_key(store, scan_id), signature,
            f"scanit-edit-write-v1\n{request.method}\n{path}\n{nonce}\n{issued_at}\n{digest}")
    if not store.consume_edit_write(scan_id, nonce, issued_at, now - lifetime):
        raise ApiError(409, "EDIT_PROOF_USED", "La confirmación ya se usó. Vuelve a confirmar el guardado.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Vincular una clave pública de edición a un escaneo anterior.")
    parser.add_argument("scan_id")
    parser.add_argument("public_key")
    args = parser.parse_args()
    store = JobStore(Settings.from_env().db_path)
    if not store.get_scan(args.scan_id):
        parser.error("El escaneo no existe.")
    try:
        key = parse_public_key(args.public_key)
    except ApiError:
        parser.error("La clave pública no es válida.")
    if not store.link_edit_key(args.scan_id, key):
        parser.error("El escaneo ya tiene un dispositivo autorizado.")
    print(f"Dispositivo de edición vinculado a {args.scan_id}.")


if __name__ == "__main__":
    main()
