# ScanIt — instrucciones para Claude

## Fuente de verdad

Leer primero `docs/MVP-SCOPE.md`. Ese documento prevalece sobre README, specs y
tasks. No implementar características marcadas como fase 2.

Orden de trabajo:

```text
Architecture → Spec → Task → Implementation → Validation
```

Implementar una task por vez y no comenzar una task si faltan sus contratos o
dependencias. Antes de decidir un comportamiento no especificado, detenerse y
pedir confirmación.

## Alcance actual del MVP

Dentro del MVP:

- iPhone 14 estándar, iOS 17 y una única `ARSession`;
- recorrido guiado y selección automática de frames;
- referencia ArUco presente en el mismo escaneo;
- FastAPI, worker, SQLite, COLMAP y Open3D;
- mediciones, `M_real`, error absoluto y relativo;
- GLB y `result.json`;
- Cloudflare R2 (bucket privado, API S3-compatible) para los artefactos finales;
- visor Three.js reutilizado en iOS mediante `WKWebView`.

Fuera del MVP: RoomPlan, Firestore, USDZ, RealityKit nativo, autenticación y
despliegue en la nube.

## Reglas técnicas

- Mantener separados `calibration_status` y `processing_status`.
- Derivar `metric_status` según `docs/contracts/storage-and-result.md`.
- Usar `snake_case` en API y JSON.
- Usar metros como unidad interna del resultado espacial.
- Documentar explícitamente toda conversión entre ARKit, COLMAP, OpenCV,
  Open3D y glTF.
- Mantener todos los umbrales ajustables en configuración.
- No guardar credenciales en el repositorio, la app iOS ni el visor web.
- No exponer el backend local a Internet.
- Los errores de API y worker deben ser explícitos; no usar fallbacks
  silenciosos.

## Validación

Cada task debe incluir los comandos ejecutados, el resultado esperado y las
limitaciones que el agente no pudo verificar en iPhone, GPU o Cloudflare R2.
