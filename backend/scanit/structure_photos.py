"""Proyección de fotos de COLMAP sobre los planos del modelo ScanIt."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import Settings
from .pipeline_error import PipelineError
from .scale import quaternion_to_rotation


@dataclass(frozen=True)
class StructurePhotoSource:
    workspace: Path
    images_dir: Path
    transform: dict[str, Any]
    settings: Settings


@dataclass
class StructurePhotoAtlas:
    texcoords: np.ndarray
    jpeg: bytes
    coverage: dict[str, float]


@dataclass(frozen=True)
class CameraView:
    image_name: str
    rotation: np.ndarray
    translation: np.ndarray
    center: np.ndarray


def _srgb_bgr(color: tuple[float, float, float]) -> np.ndarray:
    linear = np.asarray(color[::-1])
    srgb = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
    return np.rint(255 * srgb).astype(np.uint8)


def _read_photo(path: Path, width: int, height: int) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if image is None or image.shape[:2] != (height, width):
        raise PipelineError("STRUCTURE_PHOTO_INVALID", f"La foto registrada '{path.name}' no se pudo leer "
                            f"con las dimensiones de COLMAP ({width} × {height}).")
    return image


def _read_depth(workspace: Path, image_name: str) -> np.ndarray | None:
    folder = workspace / "dense" / "stereo" / "depth_maps"
    for kind in ("geometric", "photometric"):
        path = folder / f"{image_name}.{kind}.bin"
        if not path.is_file():
            continue
        data = path.read_bytes()
        header = re.match(rb"([0-9]+)&([0-9]+)&1&", data)
        if header:
            width, height = map(int, header.groups())
            if width > 0 and height > 0 and len(data) == header.end() + 4 * width * height:
                return np.frombuffer(data, dtype="<f4", offset=header.end()).reshape(height, width)
        raise PipelineError("STRUCTURE_DEPTH_INVALID", f"El mapa de profundidad '{path.name}' es inválido.")
    return None


def _plane_samples(surface: dict[str, Any], size: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    vertices = np.asarray(surface["vertices"], dtype=np.float64)
    normal = np.asarray(surface["normal"], dtype=np.float64)
    normal /= np.linalg.norm(normal)
    if surface["kind"] == "wall":
        right = np.cross([0, 1, 0], normal)
        right /= np.linalg.norm(right)
        down = np.cross(right, normal)
    else:
        right = np.array([1, 0, 0])
        down = np.array([0, 0, 1])
    basis = np.stack([right, down])
    local = vertices @ basis.T
    minimum, extent = local.min(axis=0), np.ptp(local, axis=0)
    uv = np.divide(local - minimum, extent, out=np.zeros_like(local), where=extent > 0)
    grid = np.stack(np.meshgrid(np.linspace(0, 1, size), np.linspace(0, 1, size)), axis=-1)
    samples = (minimum + grid * extent) @ basis + (vertices[0] @ normal) * normal
    mask = np.zeros((size, size), dtype=np.uint8)
    cv2.fillPoly(mask, [np.rint(uv * (size - 1)).astype(np.int32)], 1)
    return uv, samples, mask.view(np.bool_)


def _project(points: np.ndarray, view: CameraView, plane_distance: float, intrinsics: list[float],
             width: int, height: int, min_cosine: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    fx, fy, cx, cy = intrinsics
    camera_points = points @ view.rotation.T + view.translation
    z = camera_points[..., 2]
    positive = z > 0
    safe_z = np.where(positive, z, 1.0)
    x = fx * camera_points[..., 0] / safe_z + cx
    y = fy * camera_points[..., 1] / safe_z + cy
    cosine = np.divide(plane_distance, np.maximum(np.linalg.norm(camera_points, axis=-1), 1e-12))
    valid = positive & (cosine >= min_cosine) & (x >= 0) & (x <= width - 1) & (y >= 0) & (y <= height - 1)
    quality = np.where(valid, cosine ** 3 / safe_z, 0.0)
    return x.astype(np.float32), y.astype(np.float32), z, quality


def _rank_views(points: np.ndarray, normal: np.ndarray, mask: np.ndarray, views: list[CameraView],
                intrinsics: list[float], width: int, height: int, settings: Settings) -> list[tuple[CameraView, float]]:
    stride = max(1, points.shape[0] // 32)
    coarse = points[::stride, ::stride]
    polygon = mask[::stride, ::stride]
    candidates = []
    for view in views:
        distance = float((view.center - points[0, 0]) @ normal)
        if distance <= 0:
            continue
        _, _, _, quality = _project(coarse, view, distance, intrinsics, width, height,
                                    settings.structure_photo_min_view_cosine)
        quality *= polygon
        if quality.any():
            candidates.append((view, distance, quality))
    selected = []
    covered = np.zeros_like(polygon)
    while candidates and len(selected) < settings.structure_photo_max_views:
        weights = np.where(covered, 0.25, 1.0)
        index = max(range(len(candidates)), key=lambda i: float((candidates[i][2] * weights).sum()))
        view, distance, quality = candidates.pop(index)
        covered |= quality > 0
        selected.append((view, distance))
    return selected


def structure_photo_atlas(surfaces: list[dict[str, Any]], colors: list[tuple[float, float, float]],
                          source: StructurePhotoSource) -> StructurePhotoAtlas | None:
    poses_file = source.workspace / "poses.json"
    if not poses_file.is_file():
        raise PipelineError("POSES_NOT_FOUND", f"No existe {poses_file}; falta la reconstrucción SfM.")
    poses = json.loads(poses_file.read_text(encoding="utf-8"))
    width, height = poses["image_size"]
    intrinsics = poses["camera_params"]
    views = []
    for image in poses["images"]:
        rotation = quaternion_to_rotation(image["qvec_wxyz"])
        translation = np.asarray(image["tvec"], dtype=np.float64)
        views.append(CameraView(f"{image['frame_id']}.jpg", rotation, translation, -rotation.T @ translation))

    gravity = np.asarray(source.transform["gravity_rotation_colmap_to_scanit"])
    heading = np.asarray(source.transform.get("heading_rotation_scanit", np.eye(3)))
    scanit_rotation = heading @ gravity
    origin = np.asarray(source.transform["translation"])
    scale = source.transform["scale_factor"]
    settings = source.settings
    size = settings.structure_photo_tile_size
    padding = 8
    tile_size = size + 2 * padding
    columns = math.ceil(math.sqrt(len(surfaces)))
    rows = math.ceil(len(surfaces) / columns)
    atlas = np.zeros((rows * tile_size, columns * tile_size, 3), dtype=np.uint8)
    texcoords = []
    coverage = {}

    @lru_cache(maxsize=settings.structure_photo_max_views)
    def photo_and_depth(name: str) -> tuple[np.ndarray, np.ndarray | None]:
        return _read_photo(source.images_dir / name, width, height), _read_depth(source.workspace, name)

    for index, (surface, color) in enumerate(zip(surfaces, colors, strict=True)):
        uv, samples, mask = _plane_samples(surface, size)
        points = (samples - origin) @ scanit_rotation / scale
        normal = np.asarray(surface["normal"]) @ scanit_rotation
        tile = np.empty((size, size, 3), dtype=np.uint8)
        tile[:] = _srgb_bgr(color)
        best = np.zeros((size, size), dtype=np.float32)
        projections = []
        if not surface.get("inferred"):
            candidates = _rank_views(points, normal, mask, views, intrinsics, width, height, settings)
            for rank, (view, distance) in enumerate(candidates):
                x, y, z, quality = _project(points, view, distance, intrinsics, width, height,
                                            settings.structure_photo_min_view_cosine)
                visible = mask & (quality > 0)
                if not visible.any():
                    continue
                photo, depth = photo_and_depth(view.image_name)
                if depth is not None:
                    depth_y, depth_x = depth.shape
                    observed = cv2.remap(depth, (x + 0.5) * (depth_x / width) - 0.5,
                                         (y + 0.5) * (depth_y / height) - 0.5, cv2.INTER_NEAREST)
                    visible &= ~((observed > 0) & (observed < z * (1 - settings.structure_photo_occlusion_ratio)))
                    quality *= np.where(observed > 0, 1.0, 0.5)
                if not visible.any():
                    continue
                edge = cv2.distanceTransform(visible.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_3)
                feather = np.minimum(edge / settings.structure_photo_feather_pixels, 1.0)
                weight = (quality * visible * feather * (0.5 ** rank)).astype(np.float32)
                projected = cv2.remap(photo, x, y, cv2.INTER_LINEAR)
                take = weight > best
                tile[take] = projected[take]
                best[take] = weight[take]
                projections.append((projected, weight))
        fraction = float(np.count_nonzero(best) / max(np.count_nonzero(mask), 1))
        # Mezcla solo colores compatibles para suavizar uniones sin superponer objetos desalineados.
        if projections:
            blended = np.zeros_like(tile, dtype=np.float32)
            total = np.zeros_like(best)
            for projected, weight in projections:
                color_difference = np.max(cv2.absdiff(projected, tile), axis=-1)
                weight = weight * np.maximum(0, 1 - color_difference / settings.structure_photo_color_tolerance)
                blended += projected * weight[..., None]
                total += weight
            covered = total > 0
            tile[covered] = np.rint(blended[covered] / total[covered, None]).astype(np.uint8)
        if fraction < settings.structure_photo_min_coverage:
            tile[:] = _srgb_bgr(color)
            fraction = 0.0
        coverage[surface["id"]] = round(fraction, 4)
        row, column = divmod(index, columns)
        x0, y0 = column * tile_size, row * tile_size
        atlas[y0:y0 + tile_size, x0:x0 + tile_size] = cv2.copyMakeBorder(
            tile, padding, padding, padding, padding, cv2.BORDER_REPLICATE)
        texcoords.extend((uv * (size - 1) + [x0 + padding + 0.5, y0 + padding + 0.5])
                         / [atlas.shape[1], atlas.shape[0]])

    if not any(coverage.values()):
        return None
    ok, jpeg = cv2.imencode(".jpg", atlas, [cv2.IMWRITE_JPEG_QUALITY, settings.structure_photo_jpeg_quality])
    if not ok:
        raise PipelineError("STRUCTURE_PHOTOS_ENCODING_FAILED", "OpenCV no pudo codificar la textura de Estructura.")
    return StructurePhotoAtlas(np.asarray(texcoords), jpeg.tobytes(), coverage)
