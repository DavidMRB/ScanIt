import json
from dataclasses import replace

import pytest
from starlette.requests import Request

from scanit.app import create_app, get_models, save_finishes
from scanit.config import Settings
from scanit.errors import ApiError
from scanit.schemas import FinishDesignUpdate


def test_shared_design_is_editable_revisioned_and_keeps_original_result(tmp_path):
    settings = replace(Settings(), data_dir=tmp_path)
    app = create_app(settings)
    store = app.state.store
    request = Request({"type": "http", "app": app})
    scan_id = store.create_scan("iPhone", "17", "photogrammetry")["scan_id"]
    store.create_job(scan_id, {"model_mode": "both"})
    job_id = store.claim_next_job()["job_id"]
    store.complete_job(job_id, [])
    result = settings.scan_dir(scan_id) / "jobs" / job_id / "output" / "result.json"
    result.parent.mkdir(parents=True)
    original = json.dumps({"spatial_result": {"surfaces": [{"id": "wall-1"}, {"id": "floor-1"}]}})
    result.write_text(original)
    assert get_models(scan_id, request).finish_design.model_dump() == {"revision": 0, "surfaces": {}}

    body = FinishDesignUpdate(job_id=job_id, revision=0, surfaces={"wall-1": {"texture": "brick", "color": "#3A5416"}})
    response = save_finishes(scan_id, body, request)
    assert response.revision == 1
    assert get_models(scan_id, request).finish_design == response
    assert result.read_text() == original

    with pytest.raises(ApiError, match="Otro visor guardó cambios") as stale:
        save_finishes(scan_id, body, request)
    assert stale.value.status_code == 409

    unknown = FinishDesignUpdate(job_id=job_id, revision=1, surfaces={"wall-2": {"texture": "wood"}})
    with pytest.raises(ApiError) as illegal:
        save_finishes(scan_id, unknown, request)
    assert illegal.value.error_code == "UNKNOWN_FINISH_SURFACE"
    assert get_models(scan_id, request).finish_design == response

    reset = FinishDesignUpdate(job_id=job_id, revision=1, surfaces={})
    assert save_finishes(scan_id, reset, request).model_dump() == {"revision": 2, "surfaces": {}}
    assert get_models(scan_id, request).finish_design.revision == 2
