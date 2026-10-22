"""Habitación sintética texturizada para probar SfM sin un iPhone.

Caja de 4 x 2,5 x 5 m vista desde dentro por ray casting. La cámara sigue la
convención ARKit (mira a -z, y arriba); los píxeles se pasan a OpenCV con
(x, -y, -z). Las texturas son ruido multiescala, suficiente para SIFT."""

from __future__ import annotations

import cv2
import numpy as np

W, H = 1280, 960
F = 1000.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
BOX_MIN = np.array([-2.0, 0.0, -2.5])
BOX_MAX = np.array([2.0, 2.5, 2.5])
PX_PER_M = 200


def _texture(rng, width, height):
    img = np.zeros((height, width, 3), np.float32)
    for sigma, weight in ((2, 0.5), (6, 0.8), (18, 1.0), (50, 1.2)):
        noise = rng.standard_normal((height, width, 3)).astype(np.float32)
        img += weight * cv2.GaussianBlur(noise, (0, 0), sigma) * sigma
    img = (img - img.min()) / (img.max() - img.min())
    return (img * 255).astype(np.uint8)


def _textures(seed=7):
    rng = np.random.default_rng(seed)
    out = {}
    for axis in range(3):
        a, b = [i for i in range(3) if i != axis]
        size_a = BOX_MAX[a] - BOX_MIN[a]
        size_b = BOX_MAX[b] - BOX_MIN[b]
        for side in (0, 1):
            out[(axis, side)] = _texture(rng, int(size_a * PX_PER_M), int(size_b * PX_PER_M))
    return out


_TEX = _textures()


def camera_to_world_rotation(yaw, pitch):
    cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    return ry @ rx


def render(position, yaw, pitch):
    """Devuelve (imagen BGR uint8, matriz 4x4 cámara-a-mundo ARKit)."""
    rotation = camera_to_world_rotation(yaw, pitch)
    u, v = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    d_cv = np.stack([(u - K[0, 2]) / F, (v - K[1, 2]) / F, np.ones_like(u)], axis=-1)
    d_ark = d_cv * np.array([1, -1, -1], np.float32)
    d = d_ark @ rotation.T.astype(np.float32)
    o = np.asarray(position, np.float32)

    best_t = np.full((H, W), np.inf, np.float32)
    best_id = np.zeros((H, W), np.int8)
    plane_ids = []
    for axis in range(3):
        for side in (0, 1):
            plane = (BOX_MIN, BOX_MAX)[side][axis]
            with np.errstate(divide="ignore", invalid="ignore"):
                t = (plane - o[axis]) / d[..., axis]
            t = np.where(t > 1e-4, t, np.inf)
            pid = len(plane_ids)
            plane_ids.append((axis, side))
            closer = t < best_t
            best_t = np.where(closer, t, best_t)
            best_id = np.where(closer, pid, best_id)

    hit = o + d * best_t[..., None]
    image = np.zeros((H, W, 3), np.uint8)
    for pid, (axis, side) in enumerate(plane_ids):
        mask = best_id == pid
        if not mask.any():
            continue
        a, b = [i for i in range(3) if i != axis]
        map_x = ((hit[..., a] - BOX_MIN[a]) * PX_PER_M).astype(np.float32)
        map_y = ((hit[..., b] - BOX_MIN[b]) * PX_PER_M).astype(np.float32)
        sampled = cv2.remap(_TEX[(axis, side)], map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        image[mask] = sampled[mask]

    transform = np.eye(4)
    transform[:3, :3] = rotation
    transform[:3, 3] = o
    return image, transform


def room_walk(count=24, radius=0.6):
    """Vistas desde una circunferencia, mirando hacia fuera con cabeceo
    alterno: hay paralaje y solapamiento entre vistas vecinas."""
    views = []
    for i in range(count):
        angle = 2 * np.pi * i / count
        position = (radius * np.sin(angle), 1.3 + 0.05 * np.sin(3 * angle), radius * np.cos(angle))
        yaw = angle + np.pi  # mira hacia fuera: -z local apunta a (-sin, -cos) → yaw=angle+pi
        pitch = np.radians(8) * (1 if i % 2 == 0 else -1)
        views.append((position, yaw, pitch))
    return views
