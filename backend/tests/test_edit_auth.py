import base64
import hashlib
import json
import time
from dataclasses import replace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import cv2
import numpy as np
from fastapi.testclient import TestClient

from scanit.app import create_app
from scanit.config import Settings


def test_only_owner_can_authorize_scoped_edits(tmp_path):
    app = create_app(replace(Settings(), data_dir=tmp_path))
    client = TestClient(app, client=("127.0.0.1", 50000))
    store = app.state.store
    owner = Ed25519PrivateKey.generate()

    def prepare(key=None):
        scan = store.create_scan("iPhone", "17", "photogrammetry", key)
        scan_id = scan["scan_id"]
        job = store.create_job(scan_id, {"model_mode": "structure"})
        store.claim_next_job()
        job_id = job["job_id"]
        store.complete_job(job_id, [])
        output = app.state.settings.scan_dir(scan_id) / "jobs" / job_id / "output"
        output.mkdir(parents=True)
        (output / "result.json").write_text(json.dumps({"spatial_result": {
            "coordinate_system": {"unit": "m"}, "surfaces": [{"id": "wall-1"}, {
                "id": "floor-1", "kind": "floor", "vertices": [[0, 0, 0], [3, 0, 0], [3, 0, 3], [0, 0, 3]],
            }],
        }}))
        return f"/scans/{scan_id}", scan_id, job_id

    path, scan_id, job = prepare(owner.public_key().public_bytes_raw())
    legacy, _, _ = prepare()
    assert client.post(legacy + "/edit-sessions").json()["error_code"] == "EDIT_OWNER_UNREGISTERED"
    update = {"job_id": job, "revision": 0, "surfaces": {"wall-1": {"texture": "brick"}}}
    assert client.put(path + "/finishes", json=update).status_code == 403
    edit = client.post(path + "/edit-sessions").json()
    session = edit["session_id"]
    pixels = cv2.imdecode(np.frombuffer(base64.b64decode(edit["qr_png"]), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    assert cv2.QRCodeDetector().detectAndDecode(pixels)[0] == f"scanit-edit-v1:{scan_id}:{session}"
    status = path + "/edit-sessions/" + session
    headers = {"Authorization": "Bearer " + edit["token"]}
    assert client.get(status, headers=headers).json()["approved"] is False
    assert client.put(path + "/finishes", json=update, headers=headers).status_code == 403

    message = f"scanit-edit-v1\n{scan_id}\n{session}".encode()
    def proof(key):
        return {"signature": base64.b64encode(key.sign(message)).decode()}
    assert client.post(status + "/approve", json=proof(Ed25519PrivateKey.generate())).status_code == 403
    assert client.post(status + "/approve", json=proof(owner)).status_code == 204
    assert client.post(status + "/approve", json=proof(owner)).status_code == 409
    assert client.get(status, headers=headers).json()["approved"] is True
    assert client.put(legacy + "/finishes", json=update, headers=headers).status_code == 403
    assert client.put(path + "/finishes", json=update, headers=headers).json()["revision"] == 1
    layout = {"job_id": job, "revision": 0, "objects": [{"item_id": "sofa-1", "kind": "sofa", "x": 1, "z": 1,
              "width_m": 1.8, "depth_m": 0.85, "height_m": 0.8, "rotation_degrees": 90}]}
    assert client.put(path + "/furniture", json=layout).status_code == 403
    assert client.put(path + "/furniture", json=layout, headers=headers).json()["revision"] == 1
    assert client.get(path + "/models").json()["furniture_design"]["objects"] == layout["objects"]
    layout["objects"][0]["x"] = 4
    assert client.put(path + "/furniture", json=layout, headers=headers).json()["error_code"] == "FURNITURE_OUTSIDE_FLOOR"

    route = path + "/finishes"
    body = json.dumps({**update, "revision": 1}).encode()
    nonce, issued = "a" * 32, int(time.time())
    digest = hashlib.sha256(body).hexdigest()
    signed = f"scanit-edit-write-v1\nPUT\n{route}\n{nonce}\n{issued}\n{digest}".encode()
    native = {"Content-Type": "application/json", "X-ScanIt-Edit-Nonce": nonce, "X-ScanIt-Edit-Time": str(issued),
              "X-ScanIt-Edit-Signature": base64.b64encode(owner.sign(signed)).decode()}
    assert client.put(route, content=body + b" ", headers=native).status_code == 403
    assert client.put(route, content=body, headers=native).json()["revision"] == 2
    assert client.put(route, content=body, headers=native).json()["error_code"] == "EDIT_PROOF_USED"
