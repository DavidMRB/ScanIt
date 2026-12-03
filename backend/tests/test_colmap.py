import json
import shutil
import stat
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from scanit import colmap
from scanit.colmap import (ColmapParams, ColmapRunner, SfmResult, parse_text_model, reconstruct,
                           run_mvs, validate_job_parameters)
from scanit.config import Settings
from scanit.pipeline_error import PipelineError

from . import synthetic_room as room

HAVE_COLMAP = shutil.which("colmap") is not None


def params(tmp_path, **overrides):
    return replace(ColmapParams.resolve(replace(Settings(), data_dir=tmp_path), {}), **overrides)


# --- Parámetros de job -------------------------------------------------------

def test_job_parameters_validation():
    validate_job_parameters({"mvs_max_image_size": 800, "use_gpu": True, "sfm_matcher": "sequential"})
    for bad in ({"nope": 1}, {"mvs_max_image_size": "800"}, {"mvs_max_image_size": 0},
                {"use_gpu": 1}, {"sfm_matcher": "vocab_tree"}):
        with pytest.raises(ValueError):
            validate_job_parameters(bad)


def test_model_mode_parameter_is_validated_and_defaults_to_structure(tmp_path):
    validate_job_parameters({"model_mode": "both"})
    for bad in ({"model_mode": "todo"}, {"model_mode": 1}):
        with pytest.raises(ValueError):
            validate_job_parameters(bad)
    settings = replace(Settings(), data_dir=tmp_path)
    assert colmap.resolve_model_mode(settings, {}) == "structure"
    assert colmap.resolve_model_mode(settings, {"model_mode": "detail"}) == "detail"


def test_room_shape_parameter_accepts_the_three_presets():
    for shape in ("auto", "rectangular", "irregular"):
        validate_job_parameters({"room_shape": shape})
    with pytest.raises(ValueError, match="room_shape"):
        validate_job_parameters({"room_shape": "square"})


def test_align_walls_parameter_must_be_a_boolean():
    validate_job_parameters({"align_walls": True})
    validate_job_parameters({"align_walls": False})
    for bad in ({"align_walls": 1}, {"align_walls": "true"}):
        with pytest.raises(ValueError):
            validate_job_parameters(bad)


def test_structure_mode_skips_mvs_unless_it_is_requested_explicitly(tmp_path):
    settings = replace(Settings(), data_dir=tmp_path)
    assert ColmapParams.resolve(settings, {}).run_mvs is False                       # estructura: sin MVS
    assert ColmapParams.resolve(settings, {"model_mode": "detail"}).run_mvs is True
    assert ColmapParams.resolve(settings, {"model_mode": "both"}).run_mvs is True
    assert ColmapParams.resolve(settings, {"model_mode": "detail", "run_mvs": False}).run_mvs is False
    assert ColmapParams.resolve(settings, {"run_mvs": True}).run_mvs is True         # lo explícito manda
    assert ColmapParams.resolve(replace(settings, mvs_enabled=False), {"model_mode": "both"}).run_mvs is False
    assert ColmapParams.resolve(replace(settings, default_model_mode="detail"), {}).run_mvs is True


def test_job_parameters_override_server_settings(tmp_path):
    settings = replace(Settings(), data_dir=tmp_path, mvs_max_image_size=1000)
    resolved = ColmapParams.resolve(settings, {"mvs_max_image_size": 640, "run_mvs": False})
    assert resolved.mvs_max_image_size == 640 and resolved.run_mvs is False
    assert resolved.sfm_max_image_size == settings.sfm_max_image_size


# --- SfM real con COLMAP -----------------------------------------------------

def similarity_residual(estimated, truth):
    """Umeyama: error RMS de posiciones tras alinear con escala, rotación y traslación."""
    mu_e, mu_t = estimated.mean(0), truth.mean(0)
    e, t = estimated - mu_e, truth - mu_t
    u, s, vt = np.linalg.svd(t.T @ e / len(e))
    d = np.diag([1, 1, np.sign(np.linalg.det(u) * np.linalg.det(vt))])
    r = u @ d @ vt
    scale = np.trace(np.diag(s) @ d) / e.var(0).sum()
    aligned = scale * (r @ e.T).T + mu_t
    return float(np.sqrt(np.mean(np.sum((aligned - truth) ** 2, axis=1)))), float(scale)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    root = tmp_path_factory.mktemp("room")
    images = root / "frames"
    images.mkdir()
    frames, centers = [], []
    for i, (position, yaw, pitch) in enumerate(room.room_walk()):
        image, transform = room.render(position, yaw, pitch)
        fid = f"frame-{i:06d}"
        cv2.imwrite(str(images / f"{fid}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
        frames.append({"frame_id": fid, "image_width": room.W, "image_height": room.H,
                       "intrinsics": {"values": room.K.tolist()},
                       "camera_transform": {"values": transform.tolist()}})
        centers.append(transform[:3, 3])
    return root, images, frames, np.array(centers)


@pytest.mark.skipif(not HAVE_COLMAP, reason="COLMAP no instalado")
def test_sfm_on_synthetic_room(dataset, tmp_path):
    root, images, frames, truth = dataset
    logs = []
    result = reconstruct(tmp_path / "ws", images, frames, params(tmp_path, run_mvs=False), logs.append)

    sfm = result["sfm"]
    assert sfm["registered_count"] >= 22
    assert result["mvs"]["status"] == "skipped"
    assert sfm["num_points3d"] > 500 and sfm["mean_reprojection_error_px"] < 2.0
    assert Path(sfm["poses_file"]).is_file()
    assert any("imágenes registradas" in line for line in logs)

    poses = json.loads(Path(sfm["poses_file"]).read_text())
    assert poses["convention"] == "colmap-world-to-camera"
    centers = {}
    for img in poses["images"]:
        w, x, y, z = img["qvec_wxyz"]
        r = cv2.Rodrigues  # noqa: F841 (solo para dejar claro que se usa OpenCV abajo)
        rot = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        centers[img["frame_id"]] = -rot.T @ np.array(img["tvec"])
    ids = [f["frame_id"] for f in frames if f["frame_id"] in centers]
    estimated = np.array([centers[i] for i in ids])
    truth_registered = np.array([truth[int(i.split("-")[1])] for i in ids])
    rms, scale = similarity_residual(estimated, truth_registered)
    # La escala de COLMAP es arbitraria; tras una similitud las posiciones deben coincidir.
    assert rms < 0.05, f"RMS {rms:.3f} m, escala {scale:.3f}"


@pytest.mark.skipif(not HAVE_COLMAP, reason="COLMAP no instalado")
def test_too_few_registered_images_fails_explicitly(dataset, tmp_path):
    _, images, frames, _ = dataset
    with pytest.raises(PipelineError) as exc:
        reconstruct(tmp_path / "ws", images, frames,
                    params(tmp_path, run_mvs=False, min_registered_images=len(frames) + 1), lambda _: None)
    assert exc.value.error_code == "SFM_TOO_FEW_REGISTERED_IMAGES"


def test_inconsistent_image_sizes_fail_explicitly(tmp_path):
    frames = [{"frame_id": "a", "image_width": 10, "image_height": 10, "intrinsics": {"values": [[1, 0, 0]] * 3}},
              {"frame_id": "b", "image_width": 20, "image_height": 10, "intrinsics": {"values": [[1, 0, 0]] * 3}}]
    with pytest.raises(PipelineError) as exc:
        reconstruct(tmp_path / "ws", tmp_path, frames, params(tmp_path), lambda _: None)
    assert exc.value.error_code == "INCONSISTENT_IMAGE_SIZE"


def test_parse_text_model_handles_images_without_points(tmp_path):
    (tmp_path / "cameras.txt").write_text("# c\n1 PINHOLE 1280 960 1000 1000 640 480\n")
    (tmp_path / "images.txt").write_text(
        "# header\n# more\n1 1 0 0 0 0.1 0.2 0.3 1 a.jpg\n\n2 1 0 0 0 0 0 1 1 b.jpg\n1.0 2.0 -1\n")
    (tmp_path / "points3D.txt").write_text("# p\n1 0 0 0 1 1 1 0.5 1 0\n2 0 0 1 1 1 1 1.5 1 0\n")
    parsed = parse_text_model(tmp_path)
    assert [i["frame_id"] for i in parsed["images"]] == ["a", "b"]
    assert parsed["camera_params"] == [1000, 1000, 640, 480]
    assert parsed["num_points3d"] == 2 and parsed["mean_reprojection_error_px"] == pytest.approx(1.0)


# --- MVS ---------------------------------------------------------------------

@pytest.mark.skipif(not HAVE_COLMAP or colmap.colmap_has_cuda("colmap"), reason="solo para builds sin CUDA")
def test_mvs_fails_explicitly_without_cuda(tmp_path):
    runner = ColmapRunner(params(tmp_path), tmp_path / "logs", lambda _: None)
    with pytest.raises(PipelineError) as exc:
        run_mvs(tmp_path, tmp_path, _sfm(tmp_path), runner, params(tmp_path), lambda _: None)
    assert exc.value.error_code == "MVS_CUDA_UNAVAILABLE"


FAKE = '''#!{python}
import os, pathlib, sys, time
cmd, args = sys.argv[1], sys.argv[2:]
opt = lambda name: args[args.index(name) + 1]
if cmd == "-h":
    print("COLMAP 3.12.6\\n(Commit x on y with CUDA)")
elif cmd == "image_undistorter":
    out = pathlib.Path(opt("--output_path")); out.mkdir(parents=True, exist_ok=True)
    (out / "size.txt").write_text(opt("--max_image_size"))
elif cmd == "patch_match_stereo":
    size = int((pathlib.Path(opt("--workspace_path")) / "size.txt").read_text())
    if size > int(os.environ.get("FAKE_OOM_ABOVE", "1000000")):
        print("CUDA error: out of memory"); sys.exit(1)
    if os.environ.get("FAKE_MODE") == "fail":
        print("boom"); sys.exit(2)
    if os.environ.get("FAKE_MODE") == "sleep":
        time.sleep(10)
elif cmd == "stereo_fusion":
    n = os.environ.get("FAKE_POINTS", "100")
    pathlib.Path(opt("--output_path")).write_text(f"ply\\nformat ascii 1.0\\nelement vertex {{n}}\\nend_header\\n")
'''


@pytest.fixture
def fake_colmap(tmp_path):
    path = tmp_path / "fake_colmap"
    path.write_text(FAKE.format(python=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def _sfm(tmp_path):
    return SfmResult(tmp_path / "sparse" / "0", ["a", "b"], [], 10, 0.5, 1, tmp_path / "poses.json")


def _run_mvs(tmp_path, fake_colmap, **overrides):
    p = params(tmp_path, binary=fake_colmap, **overrides)
    logs = []
    runner = ColmapRunner(p, tmp_path / "logs", logs.append)
    return run_mvs(tmp_path / "ws", tmp_path, _sfm(tmp_path), runner, p, logs.append), logs


def test_mvs_success_writes_source_image_config(tmp_path, fake_colmap):
    result, _ = _run_mvs(tmp_path, fake_colmap, mvs_max_num_src_images=5)
    assert result.num_points == 100 and result.attempts == [1000]
    cfg = (tmp_path / "ws" / "dense" / "stereo" / "patch-match.cfg").read_text()
    assert cfg == "a.jpg\n__auto__, 5\nb.jpg\n__auto__, 5\n"


def test_mvs_uses_dedicated_binary_and_checks_its_cuda(tmp_path, fake_colmap):
    # El binario general no existe: solo el de MVS se ejecuta (SfM y MVS pueden usar COLMAP distintos).
    p = params(tmp_path, binary=str(tmp_path / "no-such-colmap"), mvs_binary=fake_colmap)
    logs = []
    runner = ColmapRunner(p, tmp_path / "logs", logs.append)
    result = run_mvs(tmp_path / "ws", tmp_path, _sfm(tmp_path), runner, p, logs.append)
    assert result.num_points == 100
    assert all(fake_colmap in line for line in logs if line.startswith("[mvs_"))


def test_cuda_check_reports_unrecognized_banner_instead_of_assuming(tmp_path):
    broken = tmp_path / "broken_colmap"
    broken.write_text("#!/bin/sh\necho 'docker: Cannot connect to the Docker daemon' >&2\nexit 125\n")
    broken.chmod(broken.stat().st_mode | stat.S_IEXEC)
    with pytest.raises(PipelineError) as exc:
        colmap.colmap_has_cuda(str(broken))
    assert exc.value.error_code == "COLMAP_BANNER_UNRECOGNIZED"
    assert "Docker daemon" in exc.value.message and "125" in exc.value.message


def test_mvs_binary_defaults_to_the_general_binary(tmp_path):
    assert ColmapParams.resolve(replace(Settings(), data_dir=tmp_path), {}).mvs_binary == ""
    resolved = ColmapParams.resolve(replace(Settings(), data_dir=tmp_path, colmap_mvs_binary="/x/colmap-mvs"), {})
    assert resolved.mvs_binary == "/x/colmap-mvs"


def test_mvs_reduces_image_size_on_gpu_oom(tmp_path, fake_colmap, monkeypatch):
    monkeypatch.setenv("FAKE_OOM_ABOVE", "600")
    result, logs = _run_mvs(tmp_path, fake_colmap, mvs_max_image_size=1000)
    assert result.attempts == [1000, 500] and result.max_image_size == 500
    assert any("reduciendo a 500" in line for line in logs)


def test_mvs_gpu_oom_exhausted_fails_explicitly(tmp_path, fake_colmap, monkeypatch):
    monkeypatch.setenv("FAKE_OOM_ABOVE", "100")
    with pytest.raises(PipelineError) as exc:
        _run_mvs(tmp_path, fake_colmap, mvs_max_image_size=1000)
    assert exc.value.error_code == "MVS_OUT_OF_GPU_MEMORY"
    assert "[1000, 500]" in exc.value.message  # no baja del mínimo de 400


def test_mvs_command_failure_is_reported_with_stage_code(tmp_path, fake_colmap, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    with pytest.raises(PipelineError) as exc:
        _run_mvs(tmp_path, fake_colmap)
    assert exc.value.error_code == "COLMAP_MVS_PATCH_MATCH_FAILED"


def test_mvs_timeout_and_empty_cloud(tmp_path, fake_colmap, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "sleep")
    with pytest.raises(PipelineError) as exc:
        _run_mvs(tmp_path, fake_colmap, stage_timeout=0.5)
    assert exc.value.error_code == "COLMAP_MVS_PATCH_MATCH_TIMEOUT"
    monkeypatch.setenv("FAKE_MODE", "ok")
    monkeypatch.setenv("FAKE_POINTS", "0")
    with pytest.raises(PipelineError) as exc:
        _run_mvs(tmp_path, fake_colmap)
    assert exc.value.error_code == "MVS_EMPTY_POINT_CLOUD"


def test_missing_binary_is_explicit(tmp_path):
    p = params(tmp_path, binary=str(tmp_path / "no-such-colmap"))
    with pytest.raises(PipelineError) as exc:
        ColmapRunner(p, tmp_path / "logs", lambda _: None).run("sfm_features", "feature_extractor", [])
    assert exc.value.error_code == "COLMAP_NOT_FOUND"
