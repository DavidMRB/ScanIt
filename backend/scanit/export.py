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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .config import Settings
from .measurements import apply_references
from .pipeline_error import PipelineError
from .statuses import CalibrationStatus, ScaleSource, derive_metric_status
from .store import JobStore

SCHEMA_VERSION = "1.0"
GLB_CONTENT_TYPE = "model/gltf-binary"

_ARRAY_BUFFER = 34962
_ELEMENT_ARRAY_BUFFER = 34963
_FLOAT, _UNSIGNED_INT = 5126, 5125


def _padded(data: bytes, fill: bytes) -> bytes:
    return data + fill * (-len(data) % 4)


def write_glb(path: Path, positions: np.ndarray, colors: np.ndarray | None, normals: np.ndarray | None,
              triangles: np.ndarray | None, extras: dict[str, Any], name: str = "room") -> dict[str, Any]:
    """Escribe un GLB y devuelve un resumen (`vertex_count`, `triangle_count`,
    `primitive`, `bounds`). Falla con `GLB_INVALID_GEOMETRY` si la geometría no
    es exportable."""
    positions = np.ascontiguousarray(positions, dtype="<f4").reshape(-1, 3)
    count = len(positions)
    if count == 0 or not np.isfinite(positions).all():
        raise PipelineError("GLB_INVALID_GEOMETRY", "La geometría está vacía o contiene valores no finitos.")
    if triangles is not None:
        triangles = np.ascontiguousarray(triangles, dtype="<u4").reshape(-1, 3)
        if len(triangles) == 0 or triangles.max() >= count:
            raise PipelineError("GLB_INVALID_GEOMETRY", "La malla no tiene triángulos válidos.")

    chunks: list[bytes] = []
    views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    attributes: dict[str, int] = {}

    def add(data: np.ndarray, target: int, component: int, kind: str, **accessor: Any) -> int:
        raw = data.tobytes()
        offset = sum(len(c) for c in chunks)
        chunks.append(raw)
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(raw), "target": target})
        accessors.append({"bufferView": len(views) - 1, "componentType": component, "count": int(len(data)),
                          "type": kind, **accessor})
        return len(accessors) - 1

    lo, hi = positions.min(axis=0), positions.max(axis=0)
    attributes["POSITION"] = add(positions, _ARRAY_BUFFER, _FLOAT, "VEC3",
                                 min=[float(v) for v in lo], max=[float(v) for v in hi])
    if normals is not None and len(normals) == count:
        attributes["NORMAL"] = add(np.ascontiguousarray(normals, dtype="<f4").reshape(-1, 3),
                                   _ARRAY_BUFFER, _FLOAT, "VEC3")
    if colors is not None and len(colors) == count:
        attributes["COLOR_0"] = add(np.clip(np.ascontiguousarray(colors, dtype="<f4").reshape(-1, 3), 0, 1),
                                    _ARRAY_BUFFER, _FLOAT, "VEC3")
    primitive: dict[str, Any] = {"attributes": attributes, "material": 0}
    if triangles is not None:
        primitive["indices"] = add(triangles.reshape(-1), _ELEMENT_ARRAY_BUFFER, _UNSIGNED_INT, "SCALAR")
        primitive["mode"] = 4
    else:
        primitive["mode"] = 0

    binary = b"".join(chunks)   # cada bloque es múltiplo de 4 bytes: queda alineado
    document = {
        "asset": {"version": "2.0", "generator": "ScanIt backend", "extras": extras},
        "extensionsUsed": ["KHR_materials_unlit"],
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": [primitive]}],
        "materials": [{"name": "vertex_color_unlit", "doubleSided": True,
                       "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0,
                                                "roughnessFactor": 1.0},
                       "extensions": {"KHR_materials_unlit": {}}}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    json_chunk = _padded(json.dumps(document, separators=(",", ":")).encode("utf-8"), b" ")
    bin_chunk = _padded(binary, b"\x00")
    total = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, total)
                     + struct.pack("<I4s", len(json_chunk), b"JSON") + json_chunk
                     + struct.pack("<I4s", len(bin_chunk), b"BIN\x00") + bin_chunk)
    return {"vertex_count": count, "triangle_count": 0 if triangles is None else len(triangles),
            "primitive": "triangles" if triangles is not None else "points",
            "has_colors": "COLOR_0" in attributes, "has_normals": "NORMAL" in attributes,
            "bounds": {"min": [float(v) for v in lo], "max": [float(v) for v in hi]}}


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
               cloud_source: str, transform: dict[str, Any]) -> dict[str, Any]:
    """Metadatos de origen que viajan dentro del GLB."""
    return {
        "schema_version": SCHEMA_VERSION, "scan_id": scan_id, "job_id": job_id,
        "capture_method": "photogrammetry", "source": f"colmap_sfm_{cloud_source}+open3d",
        "coordinate_system": {"name": "scanit-right-handed-y-up", "up_axis": "+y", "unit": unit,
                              "origin": "reconstruction_origin", "gltf_conversion": "identity"},
        "unit": unit, "scale_source": scale_result["scale_source"],
        "calibration_status": scale_result["calibration_status"], "metric_status": scale_result["metric_status"],
        "scale_factor": transform["scale_factor"], "scale_applied": transform["scale_applied"],
    }


def export_glb(path: Path, geometry: Any, extras: dict[str, Any]) -> dict[str, Any]:
    """Exporta la malla de Open3D (o la nube si no hay malla) a GLB."""
    mesh = geometry.mesh
    if mesh is not None and len(mesh.triangles) > 0:
        if not mesh.has_vertex_normals():
            mesh.compute_vertex_normals()
        colors = np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None
        return write_glb(path, np.asarray(mesh.vertices), colors, np.asarray(mesh.vertex_normals),
                         np.asarray(mesh.triangles), extras)
    cloud = geometry.cloud
    colors = np.asarray(cloud.colors) if cloud.has_colors() else None
    return write_glb(path, np.asarray(cloud.points), colors, None, None, extras)


# --- result.json -----------------------------------------------------------------

def _warnings(scale_result: dict[str, Any], geometry_warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [{"code": r["code"], "message": r["message"], "source": "scale"} for r in scale_result["reasons"]]
    out += [{"code": w["code"], "message": w["message"], "source": "geometry"} for w in geometry_warnings]
    return out


def model_info(scan_id: str, glb: Path) -> dict[str, Any]:
    """Bloque `model` de `result.json` para un GLB local. Identifica el objeto por
    su `storage_key`; nunca lleva una URL (las URLs prefirmadas caducan y se
    generan bajo demanda)."""
    return {"format": "glb", "storage_key": f"scans/{scan_id}/model.glb", "size_bytes": glb.stat().st_size,
            "sha256": sha256_of(glb)}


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
