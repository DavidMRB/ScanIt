# Task 011 — Generar modelos GLB

> **MVP-SCOPE §8:** solo GLB, sin USDZ; se genera junto con `result.json`.

## Specs
- 07-3d-models.md
- 05-3d-reconstruction.md

## Tipo
**MVP / pipeline común**

## Objetivo
Generar modelos distribuibles a partir de la representación espacial común.

## Implementar
- adaptación de geometría;
- GLB/glTF para web;
- paquete de resultado para web y para el visor `WKWebView`;
- preservación de escala/orientación;
- normalización de unidades;
- metadatos de origen;
- estado métrico.

## Restricción

USDZ y RealityKit nativo están fuera del MVP. En iOS se utilizará el visor
Three.js dentro de `WKWebView`.

## Criterios

- El modelo fotogramétrico puede abrirse en web.
- El mismo GLB puede cargarse en el visor web y en `WKWebView`.
- Se preservan unidades, orientación y fuente de escala.
- RoomPlan podrá utilizar el mismo adaptador en fase 2; no se implementa en
  esta task.

## Implementación

`backend/scanit/export.py`, `conversion_stage` en `worker.py` (estado `CONVERTING`).
Alcance estricto: GLB y `result.json` en disco local; la publicación en R2 y las
reglas/CORS son de la Task 012, el visor de las 013-015.

- GLB (glTF 2.0 binario) con un exportador mínimo propio: una malla con
  posiciones, normales, colores `COLOR_0` e índices (o la nube de puntos, `mode`
  0, si no hay malla) y material `KHR_materials_unlit`. Se evitó el escritor de
  Open3D porque no conserva colores por vértice ni metadatos.
- Orientación y unidades: la geometría ya está en `scanit-right-handed-y-up`
  (x derecha, y arriba, z hacia el observador), que es la convención de glTF; la
  conversión es la identidad. La unidad es el metro solo con escala aplicada; si
  no, `asset.extras.unit = "arbitrary_unit"` aunque glTF suponga metros.
- `asset.extras` preserva escala (`scale_factor`, `scale_applied`), orientación,
  unidades, origen, método de origen, `scale_source`, `calibration_status` y
  `metric_status`.
- `result.json` (`assemble_result`): los campos de
  `docs/contracts/storage-and-result.md` más `job_id`, `generated_at`, `scale`,
  `provenance`, `dimensions` y `quality`. Se ensambla desde el `JobStore` y los
  archivos del job, por lo que se puede **regenerar** (p. ej. tras registrar
  `m_real`, que reflejará el error) sin repetir la reconstrucción. Las mediciones
  aproximadas y sin escala se conservan etiquetadas. `publication_status` es
  `NOT_PUBLISHED` hasta la Task 012; el contrato de ejemplo muestra `PUBLISHED`.
- Salida en `jobs/<job_id>/output/{model.glb, result.json}`. El job pasa a
  `COMPLETED` con artefactos
  `{name, kind, content_type, local_path, storage_path, size_bytes, sha256}`;
  `storage_path` es el destino previsto `scans/{scan_id}/...`. La forma de estos
  artefactos es provisional hasta que la 012 la fije.
- Errores: `GLB_INVALID_GEOMETRY` (vacía, no finita o índices fuera de rango),
  `RESULT_INPUTS_MISSING`.
- El pipeline deja de terminar en `PIPELINE_NOT_IMPLEMENTED`: un job con
  reconstrucción válida termina `COMPLETED` (el cierre lo hace la etapa de
  publicación de las Tasks 012/012b).
- Decisión de la 006d: si el usuario continúa tras una comprobación previa
  insuficiente, la escala nunca queda `VALIDATED` (`cap_after_failed_precheck` en
  `scale.py`): se rebaja a `REFERENCE_DETECTED` / `approximate` con el motivo
  `PRECHECK_INSUFFICIENT`, que llega a `warnings` de `result.json`.

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest   # 100 tests (~70 s)
```

Verificado: 100 tests, 9 nuevos en `tests/test_export.py` y 2 en `test_scale.py`.
GLB: estructura (cabecera, bloques, accesores, mín/máx, índices, alineación),
ida y vuelta de posiciones, colores e índices, apertura con Open3D, nube de
puntos como alternativa, geometría inválida, y preservación de orientación,
unidades y metadatos de escala sobre la geometría real de `process_geometry`.
`result.json`: campos del contrato, estados coherentes con `derive_metric_status`,
regeneración con `m_real`, escala nula y entradas ausentes. Flujo completo API →
worker → COLMAP real → escala → geometría → mediciones → GLB: el job termina
`COMPLETED`, `/models` lista ambos artefactos y el GLB se abre con Open3D.

No verificado: apertura del GLB en Three.js / `WKWebView` (Tasks 013-014) ni en
otros visores, MVS denso (sin CUDA; la malla viene de la nube dispersa), un
escaneo real del iPhone y el tamaño de GLB con nubes reales. El punto de control
de la sección 11 **sigue pendiente**: falta un escaneo real con ArUco y al menos
tres medidas físicas con cinta o medidor láser.
