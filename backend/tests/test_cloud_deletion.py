import base64
import time
import uuid
from dataclasses import replace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings
from scanit.publication import storage_key
from scanit.statuses import PublicationStatus


class DeleteStorage:
    def __init__(self):
        self.objects = set()
        self.fail_result = False

    def delete(self, key):
        if self.fail_result and key.endswith("/result.json"):
            raise ConnectionError("borrado parcial simulado")
        self.objects.discard(key)


def sign(key, scan_id, issued_at=None):
    request_id = str(uuid.uuid4())
    if issued_at is None:
        issued_at = int(time.time())
    message = f"scanit-delete-r2-v1\n{scan_id}\n{request_id}\n{issued_at}".encode()
    signature = base64.b64encode(key.sign(message)).decode()
    return {"request_id": request_id, "issued_at": issued_at, "signature": signature}


def make_scan(tmp_path, owner=None):
    settings = replace(Settings(), data_dir=tmp_path)
    storage = DeleteStorage()
    app = create_app(settings, storage=storage)
    client = TestClient(app)
    body = {"device_model": "iPhone14,7", "ios_version": "17.5"}
    if owner is not None:
        body["deletion_public_key"] = base64.b64encode(owner.public_key().public_bytes_raw()).decode()
    created = client.post("/scans", json=body)
    assert created.status_code == 201 and "deletion_public_key" not in created.json()
    scan_id = created.json()["scan_id"]
    store = app.state.store
    job = store.create_job(scan_id, {})
    store.complete_job(job["job_id"], [])
    store.save_publication(scan_id, job["job_id"], PublicationStatus.PUBLISHED)
    storage.objects.update(storage_key(scan_id, name) for name in ("model.glb", "result.json"))
    captures = settings.scan_dir(scan_id) / "frames"
    captures.mkdir(parents=True)
    jpeg = captures / "captura.jpg"
    jpeg.write_bytes(b"captura local")
    return client, storage, store, scan_id, jpeg


def test_only_original_device_can_delete_r2_and_captures_survive(tmp_path):
    owner, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    client, storage, store, scan_id, jpeg = make_scan(tmp_path, owner)
    endpoint = f"/scans/{scan_id}/publication"

    denied = client.request("DELETE", endpoint, json=sign(other, scan_id))
    assert denied.status_code == 403 and denied.json()["error_code"] == "DELETION_NOT_AUTHORIZED"
    expired = client.request("DELETE", endpoint, json=sign(owner, scan_id, issued_at=int(time.time()) - 300))
    assert expired.status_code == 403 and expired.json()["error_code"] == "DELETION_PROOF_EXPIRED"
    assert len(storage.objects) == 2

    proof = sign(owner, scan_id)
    deleted = client.request("DELETE", endpoint, json=proof)
    assert deleted.status_code == 200 and deleted.json() == {"publication_status": "NOT_PUBLISHED"}
    assert not storage.objects and jpeg.read_bytes() == b"captura local"
    assert store.completed_job(scan_id) is not None
    replay = client.request("DELETE", endpoint, json=proof)
    assert replay.status_code == 409 and replay.json()["error_code"] == "DELETION_PROOF_USED"


def test_legacy_scan_has_no_deletion_permission(tmp_path):
    client, storage, _, scan_id, _ = make_scan(tmp_path)
    result = client.request("DELETE", f"/scans/{scan_id}/publication", json=sign(Ed25519PrivateKey.generate(), scan_id))
    assert result.status_code == 403 and result.json()["error_code"] == "DELETION_UNAVAILABLE"
    assert len(storage.objects) == 2


def test_partial_deletion_stops_url_signing_and_can_be_retried(tmp_path):
    owner = Ed25519PrivateKey.generate()
    client, storage, store, scan_id, _ = make_scan(tmp_path, owner)
    endpoint = f"/scans/{scan_id}/publication"
    storage.fail_result = True
    failed = client.request("DELETE", endpoint, json=sign(owner, scan_id))
    assert failed.status_code == 502 and failed.json()["error_code"] == "R2_DELETE_FAILED"
    assert store.get_publication(scan_id)["status"] == "FAILED"
    models = client.get(f"/scans/{scan_id}/models").json()
    assert models["publication_status"] == "FAILED"
    assert storage.objects == {storage_key(scan_id, "result.json")}
    storage.fail_result = False
    assert client.request("DELETE", endpoint, json=sign(owner, scan_id)).status_code == 200
    assert not storage.objects
