import json
from dataclasses import replace
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from scanit.config import Settings
from scanit.export import export_glb, read_glb_document
from scanit.structure_photos import StructurePhotoSource


@pytest.mark.parametrize("rotate_heading", [False, True])
def test_structure_projects_jpeg_and_hides_a_foreground_object(tmp_path, rotate_heading):
    surface = {"id": "wall-1", "kind": "wall", "normal": [0, 0, -1],
               "vertices": [[-1, 1, 3], [1, 1, 3], [1, -1, 3], [-1, -1, 3]]}
    room = SimpleNamespace(spatial_result={"surfaces": [surface]})
    image = np.full((64, 64, 3), (30, 110, 190), np.uint8)
    assert cv2.imwrite(str(tmp_path / "frame.jpg"), image)
    (tmp_path / "poses.json").write_text(json.dumps({
        "camera_params": [64, 64, 32, 32], "image_size": [64, 64],
        "images": [{"frame_id": "frame", "qvec_wxyz": [1, 0, 0, 0], "tvec": [0, 0, 0]}],
    }), encoding="utf-8")
    depth_maps = tmp_path / "dense/stereo/depth_maps"
    depth_maps.mkdir(parents=True)
    depth = np.full((64, 64), 3, dtype="<f4")
    depth[27:37, 27:37] = 1
    (depth_maps / "frame.jpg.geometric.bin").write_bytes(b"64&64&1&" + depth.tobytes())
    transform = {
        "gravity_rotation_colmap_to_scanit": np.eye(3).tolist(), "translation": [0, 0, 0], "scale_factor": 1,
    }
    if rotate_heading:
        heading = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]])
        transform["heading_rotation_scanit"] = heading.tolist()
        surface["vertices"] = (np.asarray(surface["vertices"]) @ heading.T).tolist()
        surface["normal"] = (heading @ surface["normal"]).tolist()
    source = StructurePhotoSource(tmp_path, tmp_path, transform, replace(Settings(), structure_photo_tile_size=64))

    path = tmp_path / "room.glb"
    export_glb(path, room, {}, "structure", structure_photos=source)
    doc, binary = read_glb_document(path)
    attributes = doc["meshes"][0]["primitives"][0]["attributes"]
    assert "TEXCOORD_0" in attributes and "_FLAT_COLOR" in attributes and "COLOR_0" not in attributes
    coverage = doc["asset"]["extras"]["structure_photo_coverage"]["wall-1"]
    assert 0.90 < coverage < 0.99
    image_def = doc["images"][0]
    view = doc["bufferViews"][image_def["bufferView"]]
    material = doc["materials"][doc["meshes"][0]["primitives"][0]["material"]]
    assert image_def["mimeType"] == "image/jpeg"
    assert material["doubleSided"] is False
    assert material["pbrMetallicRoughness"]["baseColorTexture"]["index"] == 0
    jpeg = binary[view["byteOffset"]:view["byteOffset"] + view["byteLength"]]
    atlas = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert np.allclose(atlas[20, 20], image[20, 20], atol=5)
    assert atlas[40, 40].min() > 190

    surface["inferred"] = True
    export_glb(path, room, {}, "structure", structure_photos=source)
    plain, _ = read_glb_document(path)
    assert "images" not in plain
    assert "COLOR_0" in plain["meshes"][0]["primitives"][0]["attributes"]
