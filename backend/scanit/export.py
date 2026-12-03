"""Generación del GLB y de `result.json` (Task 011).

GLB
---
Se escribe con un exportador mínimo propio (JSON + BIN de glTF 2.0) para
controlar el contenido y no depender del escritor de Open3D, que no conserva
colores por vértice ni metadatos. Una sola malla con posiciones, normales,
colores `COLOR_0` e índices; sin malla, la nube de puntos (`mode` 0). El
material es `KHR_materials_unlit`: los colores de fotogrametría ya llevan la
iluminación de la captura.

Sistema de coordenadas: la geometría de Open3D ya está en
`scanit-right-handed-y-up` (x derecha, y arriba, z hacia el observador), que es
la convención de glTF (+Y arriba, +Z al frente, mano derecha). La conversión
`scanit → glTF` es la identidad; no se reordena ningún eje. La unidad es el
metro solo cuando se aplicó una escala; si no, `asset.extras.unit` vale
`arbitrary_unit` y las coordenadas **no** están en metros aunque glTF las
suponga así.

`asset.extras` conserva escala, orientación, unidades, origen, método de
origen, `scale_source`, `calibration_status` y `metric_status`.

`result.json`
-------------
Contrato de `docs/contracts/storage-and-result.md`, con la geometría de
`docs/contracts/spatial-result.md` en `spatial_result`. Se ensambla desde lo que
hay en disco y en el `JobStore` (`assemble_result`), de modo que se puede
regenerar —por ejemplo tras registrar `m_real`— sin repetir la reconstrucción.
`publication_status` refleja el estado real; la publicación en R2 es de las Tasks
012/012b y nunca escribe URLs en este archivo.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .config import MODEL_MODES, Settings
from .measurements import apply_references
from .pipeline_error import PipelineError
from .shell import polygon_area, triangulate
from .statuses import CalibrationStatus, ScaleSource, derive_metric_status
from .store import JobStore
from .structure_photos import StructurePhotoAtlas, StructurePhotoSource, structure_photo_atlas

SCHEMA_VERSION = "1.0"
GLB_CONTENT_TYPE = "model/gltf-binary"

_ARRAY_BUFFER = 34962
_ELEMENT_ARRAY_BUFFER = 34963
_FLOAT, _UNSIGNED_INT = 5126, 5125


def _padded(data: bytes, fill: bytes) -> bytes:
    return data + fill * (-len(data) % 4)


@dataclass
class GlbLayer:
    """Una malla (o nube) nombrada del GLB. Cada capa es un nodo: el visor las muestra u oculta por nombre."""
    name: str
    positions: np.ndarray
    colors: np.ndarray | None = None
    normals: np.ndarray | None = None
    triangles: np.ndarray | None = None
    double_sided: bool = True      # False: solo se ve la cara frontal (la estructura se ve desde dentro)
    photos: StructurePhotoAtlas | None = None


def write_glb(path: Path, positions: np.ndarray, colors: np.ndarray | None, normals: np.ndarray | None,
              triangles: np.ndarray | None, extras: dict[str, Any], name: str = "room") -> dict[str, Any]:
    """Escribe un GLB de una sola capa y devuelve un resumen (`vertex_count`, `triangle_count`,
    `primitive`, `bounds`). Falla con `GLB_INVALID_GEOMETRY` si la geometría no es exportable."""
    summary = write_glb_layers(path, [GlbLayer(name, positions, colors, normals, triangles)], extras)
    summary.pop("layers")            # resumen de siempre; el detalle por capa es de `write_glb_layers`
    return summary


def write_glb_layers(path: Path, layers: list[GlbLayer], extras: dict[str, Any]) -> dict[str, Any]:
    """Escribe un GLB con una malla por capa (un nodo por capa, con el nombre de la capa)."""
    if not layers:
        raise PipelineError("GLB_INVALID_GEOMETRY", "No hay ninguna capa que exportar.")
    chunks: list[bytes] = []
    views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []

    def add_view(raw: bytes, **fields: Any) -> int:
        offset = sum(len(c) for c in chunks)
        chunks.append(_padded(raw, b"\x00"))
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(raw), **fields})
        return len(views) - 1

    def add(data: np.ndarray, target: int, component: int, kind: str, **accessor: Any) -> int:
        view = add_view(data.tobytes(), target=target)
        accessors.append({"bufferView": view, "componentType": component, "count": int(len(data)),
                          "type": kind, **accessor})
        return len(accessors) - 1

    unlit = {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0, "roughnessFactor": 1.0}
    materials = [{"name": "vertex_color_unlit", "doubleSided": True, "pbrMetallicRoughness": unlit,
                  "extensions": {"KHR_materials_unlit": {}}}]
    if not all(layer.double_sided for layer in layers):
        materials.append({**materials[0], "name": "vertex_color_unlit_front_only", "doubleSided": False})
    images: list[dict[str, Any]] = []
    textures: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    layer_summaries: list[dict[str, Any]] = []
    lows, highs = [], []
    for layer in layers:
        positions = np.ascontiguousarray(layer.positions, dtype="<f4").reshape(-1, 3)
        count = len(positions)
        if count == 0 or not np.isfinite(positions).all():
            raise PipelineError("GLB_INVALID_GEOMETRY",
                                f"La capa '{layer.name}' está vacía o contiene valores no finitos.")
        triangles = layer.triangles
        if triangles is not None:
            triangles = np.ascontiguousarray(triangles, dtype="<u4").reshape(-1, 3)
            if len(triangles) == 0 or triangles.max() >= count:
                raise PipelineError("GLB_INVALID_GEOMETRY", f"La capa '{layer.name}' no tiene triángulos válidos.")
        attributes: dict[str, int] = {}
        lo, hi = positions.min(axis=0), positions.max(axis=0)
        attributes["POSITION"] = add(positions, _ARRAY_BUFFER, _FLOAT, "VEC3",
                                     min=[float(v) for v in lo], max=[float(v) for v in hi])
        if layer.normals is not None and len(layer.normals) == count:
            attributes["NORMAL"] = add(np.ascontiguousarray(layer.normals, dtype="<f4").reshape(-1, 3),
                                       _ARRAY_BUFFER, _FLOAT, "VEC3")
        if layer.colors is not None and len(layer.colors) == count:
            color_attribute = "_FLAT_COLOR" if layer.photos is not None else "COLOR_0"
            attributes[color_attribute] = add(np.clip(np.ascontiguousarray(layer.colors, dtype="<f4").reshape(-1, 3), 0, 1),
                                              _ARRAY_BUFFER, _FLOAT, "VEC3")
        material_index = 0 if layer.double_sided else 1
        if layer.photos is not None:
            uv = np.ascontiguousarray(layer.photos.texcoords, dtype="<f4")
            if uv.shape != (count, 2) or not np.isfinite(uv).all():
                raise PipelineError("GLB_INVALID_GEOMETRY", f"La capa '{layer.name}' tiene coordenadas UV inválidas.")
            attributes["TEXCOORD_0"] = add(uv, _ARRAY_BUFFER, _FLOAT, "VEC2")
            textures.append({"source": len(images)})
            images.append({"bufferView": add_view(layer.photos.jpeg), "mimeType": "image/jpeg"})
            materials.append({
                **materials[material_index], "name": "structure_photos",
                "pbrMetallicRoughness": {**unlit, "baseColorTexture": {"index": len(textures) - 1}},
            })
            material_index = len(materials) - 1
        primitive: dict[str, Any] = {"attributes": attributes, "material": material_index}
        if triangles is not None:
            primitive["indices"] = add(triangles.reshape(-1), _ELEMENT_ARRAY_BUFFER, _UNSIGNED_INT, "SCALAR")
            primitive["mode"] = 4
        else:
            primitive["mode"] = 0
        meshes.append({"name": layer.name, "primitives": [primitive]})
        lows.append(lo)
        highs.append(hi)
        layer_summaries.append({"name": layer.name, "vertex_count": count,
                                "triangle_count": 0 if triangles is None else len(triangles),
                                "primitive": "triangles" if triangles is not None else "points",
                                "has_colors": "COLOR_0" in attributes or layer.photos is not None,
                                "has_normals": "NORMAL" in attributes})
        if layer.photos is not None:
            layer_summaries[-1]["photo_coverage"] = layer.photos.coverage

    binary = b"".join(chunks)
    document = {
        "asset": {"version": "2.0", "generator": "ScanIt backend", "extras": extras},
        "extensionsUsed": ["KHR_materials_unlit"],
        "scene": 0,
        "scenes": [{"nodes": list(range(len(layers)))}],
        "nodes": [{"name": layer.name, "mesh": i} for i, layer in enumerate(layers)],
        "meshes": meshes,
        "materials": materials,
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    if images:
        document.update(images=images, textures=textures)
    json_chunk = _padded(json.dumps(document, separators=(",", ":")).encode("utf-8"), b" ")
    bin_chunk = _padded(binary, b"\x00")
    total = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, total)
                     + struct.pack("<I4s", len(json_chunk), b"JSON") + json_chunk
                     + struct.pack("<I4s", len(bin_chunk), b"BIN\x00") + bin_chunk)
    first = layer_summaries[0]
    return {"vertex_count": sum(c["vertex_count"] for c in layer_summaries),
            "triangle_count": sum(c["triangle_count"] for c in layer_summaries),
            "primitive": first["primitive"] if len(layer_summaries) == 1 else "triangles",
            "has_colors": all(c["has_colors"] for c in layer_summaries),
            "has_normals": all(c["has_normals"] for c in layer_summaries),
            "bounds": {"min": [float(v) for v in np.min(lows, axis=0)], "max": [float(v) for v in np.max(highs, axis=0)]},
            "layers": layer_summaries}


def read_glb_document(path: Path) -> tuple[dict[str, Any], bytes]:
    """Lee y valida la estructura de un GLB propio: (JSON, BIN)."""
    data = path.read_bytes()
    if data[:4] != b"glTF":
        raise ValueError("no es un GLB")
    version, total = struct.unpack("<II", data[4:12])
    if version != 2 or total != len(data):
        raise ValueError("cabecera GLB inconsistente")
    json_length, json_type = struct.unpack("<I4s", data[12:20])
    document = json.loads(data[20:20 + json_length])
    bin_start = 20 + json_length
    bin_length, bin_type = struct.unpack("<I4s", data[bin_start:bin_start + 8])
    if json_type != b"JSON" or bin_type != b"BIN\x00":
        raise ValueError("bloques GLB inesperados")
    return document, data[bin_start + 8:bin_start + 8 + bin_length]


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def glb_extras(scan_id: str, job_id: str, unit: str, scale_result: dict[str, Any],
               cloud_source: str, transform: dict[str, Any], mode: str = "detail") -> dict[str, Any]:
    """Metadatos de origen que viajan dentro del GLB. `mode` es el modo del modelo (ver `MODEL_MODES`)."""
    return {
        "model_mode": mode, "layers": list(_MODE_LAYERS[mode]), "default_layer": _MODE_LAYERS[mode][0],
        "schema_version": SCHEMA_VERSION, "scan_id": scan_id, "job_id": job_id,
        "capture_method": "photogrammetry", "source": f"colmap_sfm_{cloud_source}+open3d",
        "coordinate_system": {"name": "scanit-right-handed-y-up", "up_axis": "+y", "unit": unit,
                              "origin": "reconstruction_origin", "gltf_conversion": "identity"},
        "unit": unit, "scale_source": scale_result["scale_source"],
        "calibration_status": scale_result["calibration_status"], "metric_status": scale_result["metric_status"],
        "scale_factor": transform["scale_factor"], "scale_applied": transform["scale_applied"],
    }


# Capas del GLB por modo. La primera es la que el visor muestra por defecto.
_MODE_LAYERS = {"structure": ("structure",), "detail": ("detail",), "both": ("structure", "detail")}

# Colores de la estructura (sin sombreado, el material es unlit): tonos distintos por superficie para que
# se lea el volumen. Son solo estéticos; no llevan información de la captura.
_FLOOR_COLOR = (0.58, 0.54, 0.49)
_CEILING_COLOR = (0.94, 0.94, 0.94)
_WALL_COLORS = ((0.86, 0.85, 0.81), (0.78, 0.80, 0.84))
_INFERRED_TINT = (0.72, 0.78, 0.90)       # las paredes inferidas se ven con un tinte azulado


def structure_layer(spatial_result: dict[str, Any], photo_source: StructurePhotoSource | None = None) -> GlbLayer:
    """Capa "estructura": suelo, techo y paredes del `spatial_result` como superficies planas.

    Cada superficie lleva sus propios vértices (sombreado plano) y el sentido de giro hace que la cara
    frontal mire al **interior** de la habitación; el material solo dibuja la cara frontal, así que desde
    fuera se ve el interior de las paredes lejanas y el suelo, y el techo no tapa la vista."""
    positions: list[list[float]] = []
    colors: list[tuple[float, float, float]] = []
    normals: list[list[float]] = []
    triangles: list[tuple[int, int, int]] = []
    surface_colors: list[tuple[float, float, float]] = []
    wall_index = 0
    for surface in spatial_result["surfaces"]:
        vertices = np.array(surface["vertices"], dtype=float)
        if len(vertices) < 3:
            raise PipelineError("GLB_INVALID_GEOMETRY", f"La superficie '{surface['id']}' tiene menos de 3 vértices.")
        kind = surface["kind"]
        if kind == "wall":
            color = _INFERRED_TINT if surface.get("inferred") else _WALL_COLORS[wall_index % len(_WALL_COLORS)]
            wall_index += 1
        else:
            color = _FLOOR_COLOR if kind == "floor" else _CEILING_COLOR
        base = len(positions)
        if len(vertices) == 4 and kind == "wall":
            local = [(0, 1, 2), (0, 2, 3)]
        else:
            xz = vertices[:, [0, 2]]
            order = list(range(len(vertices))) if polygon_area(xz) > 0 else list(range(len(vertices)))[::-1]
            try:
                ccw = triangulate(xz[order])
            except ValueError as exc:
                raise PipelineError("GLB_INVALID_GEOMETRY",
                                    f"No se pudo triangular '{surface['id']}': {exc}") from exc
            local = [(order[a], order[b], order[c]) for a, b, c in ccw]     # antihorario en (x, z): normal -y
            if surface["normal"][1] > 0:
                local = [(a, c, b) for a, b, c in local]                  # el suelo mira hacia +y
        positions.extend(vertices.tolist())
        surface_colors.append(color)
        colors.extend([color] * len(vertices))
        normals.extend([surface["normal"]] * len(vertices))
        triangles.extend((base + a, base + b, base + c) for a, b, c in local)
    if not triangles:
        raise PipelineError("STRUCTURE_NOT_AVAILABLE", "No hay superficies con las que construir la estructura.")
    photos = (structure_photo_atlas(spatial_result["surfaces"], surface_colors, photo_source)
              if photo_source is not None else None)
    return GlbLayer("structure", np.array(positions), np.array(colors), np.array(normals), np.array(triangles),
                    double_sided=False, photos=photos)


def detail_layer(geometry: Any) -> GlbLayer:
    """Capa "detalle": la malla de Open3D (o la nube de puntos si no hay malla)."""
    mesh = geometry.mesh
    if mesh is not None and len(mesh.triangles) > 0:
        if not mesh.has_vertex_normals():
            mesh.compute_vertex_normals()
        colors = np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None
        return GlbLayer("detail", np.asarray(mesh.vertices), colors, np.asarray(mesh.vertex_normals),
                        np.asarray(mesh.triangles))
    cloud = geometry.cloud
    colors = np.asarray(cloud.colors) if cloud.has_colors() else None
    return GlbLayer("detail", np.asarray(cloud.points), colors, None, None)


def export_glb(path: Path, geometry: Any, extras: dict[str, Any], mode: str = "detail",
               *, structure_photos: StructurePhotoSource | None = None) -> dict[str, Any]:
    """Exporta el modelo a GLB según el modo: `structure` (habitación cerrada), `detail` (malla densa) o
    `both` (ambas capas; el visor muestra primero la estructura). Con `mode="detail"` el resultado es el de
    siempre: un único nodo con la malla (o la nube)."""
    if mode not in MODEL_MODES:
        raise PipelineError("INVALID_MODEL_MODE", f"Modo de modelo desconocido '{mode}'; admitidos: {MODEL_MODES}.")
    layers: list[GlbLayer] = []
    for name in _MODE_LAYERS[mode]:
        layers.append(structure_layer(geometry.spatial_result, structure_photos)
                      if name == "structure" else detail_layer(geometry))
    structure = layers[0]
    if structure.photos is not None:
        extras = {**extras, "structure_photo_coverage": structure.photos.coverage}
    summary = write_glb_layers(path, layers, extras)
    summary["mode"] = mode
    return summary


# --- result.json -----------------------------------------------------------------

def _warnings(scale_result: dict[str, Any], geometry_warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [{"code": r["code"], "message": r["message"], "source": "scale"} for r in scale_result["reasons"]]
    out += [{"code": w["code"], "message": w["message"], "source": "geometry"} for w in geometry_warnings]
    return out


def model_info(scan_id: str, glb: Path, mode: str | None = None) -> dict[str, Any]:
    """Bloque `model` de `result.json` para un GLB local. Identifica el objeto por
    su `storage_key`; nunca lleva una URL (las URLs prefirmadas caducan y se
    generan bajo demanda)."""
    info = {"format": "glb", "storage_key": f"scans/{scan_id}/model.glb", "size_bytes": glb.stat().st_size,
            "sha256": sha256_of(glb)}
    if mode is not None:
        info["mode"] = mode
        info["layers"] = list(_MODE_LAYERS[mode])
    return info


def assemble_result(store: JobStore, settings: Settings, scan_id: str, job_id: str,
                    model: dict[str, Any], publication_status: str | None = None) -> dict[str, Any]:
    """Ensambla `result.json` desde el `JobStore` y los archivos del job. Las
    mediciones llevan el `m_real` más reciente y su error, así que se puede
    regenerar tras registrar `m_real`. `publication_status` se fija solo al
    publicar (el archivo subido ya debe decir `PUBLISHED`); si no, es el del
    escaneo."""
    scan = store.get_scan(scan_id)
    scale_result = store.get_scale_result(scan_id)
    if scan is None or scale_result is None:
        raise PipelineError("RESULT_INPUTS_MISSING", f"Faltan el escaneo o su escala para '{scan_id}'.")
    job_dir = settings.scan_dir(scan_id) / "jobs" / job_id
    geometry = json.loads((job_dir / "geometry" / "geometry.json").read_text(encoding="utf-8"))
    colmap = json.loads((job_dir / "colmap" / "colmap_result.json").read_text(encoding="utf-8"))

    scale_source = ScaleSource(scan["scale_source"])
    calibration = CalibrationStatus(scan["calibration_status"])
    metric_status = derive_metric_status(scale_source, calibration)
    sfm, mvs = colmap["sfm"], colmap["mvs"]
    measurements = apply_references(store.list_measurements(scan_id), store.list_measurement_references(scan_id))
    return {
        "schema_version": SCHEMA_VERSION,
        "scan_id": scan_id,
        "job_id": job_id,
        "created_at": scan["created_at"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "capture_method": scan["capture_method"],
        "scale_source": scale_source.value,
        "calibration_status": calibration.value,
        "processing_status": "COMPLETED",
        "publication_status": publication_status or scan["publication_status"],
        "warnings": _warnings(scale_result, geometry["warnings"]),
        "metric_status": metric_status.value,
        "scale": {"scale_factor": scale_result["scale_factor"], "unit": geometry["spatial_result"]["coordinate_system"]["unit"],
                  "board_id": scale_result.get("board_id"), "reasons": scale_result["reasons"],
                  "separation": scale_result.get("separation")},
        "provenance": {
            "reconstruction": "colmap_sfm+mvs" if mvs.get("status") == "completed" else "colmap_sfm",
            "geometry": "open3d", "cloud_source": geometry["quality"]["cloud_source"],
            "registered_images": sfm["registered_count"], "unregistered_images": len(sfm["unregistered_frame_ids"]),
            "sparse_points": sfm["num_points3d"], "mean_reprojection_error_px": sfm["mean_reprojection_error_px"],
        },
        "dimensions": geometry["dimensions"],
        "quality": geometry["quality"],
        "spatial_result": geometry["spatial_result"],
        "measurements": measurements,
        "model": model,
    }


def conversion_artifacts(scan_id: str, job_id: str, output_dir: Path, scan_dir: Path) -> list[dict[str, Any]]:
    """Artefactos del job, identificados por `storage_key` (`scans/{scan_id}/...`,
    la clave del objeto en el almacenamiento). No llevan URL: `GET /models` genera
    una URL prefirmada bajo demanda."""
    entries = [("model.glb", "model", GLB_CONTENT_TYPE), ("result.json", "result", "application/json")]
    return [{"name": name, "kind": kind, "content_type": content_type,
             "local_path": str((output_dir / name).relative_to(scan_dir)),
             "storage_key": f"scans/{scan_id}/{name}", "size_bytes": (output_dir / name).stat().st_size,
             "sha256": sha256_of(output_dir / name)}
            for name, kind, content_type in entries]
