# Task 016 — Integración extremo a extremo

## Specs
- 10-integration.md
- 00-system-architecture.md
- 04-backend-processing.md

## Tipo
**MVP / pipeline principal sin LiDAR**

## Objetivo
Conectar el flujo completo del iPhone 14 desde captura guiada hasta resultado.

## Implementar
1. Crear sesión.
2. Ofrecer referencia métrica o “Hacerlo después”.
3. Capturar con una única `ARSession`.
4. Seleccionar frames.
5. Subir datos por lotes.
6. Crear job.
7. Ejecutar COLMAP.
8. Procesar con Open3D.
9. Aplicar escala cuando exista referencia válida.
10. Calcular planos y dimensiones.
11. Registrar referencias reales.
12. Calcular mediciones/error.
13. Generar modelos.
14. Publicar `model.glb` y `result.json` en Cloudflare R2.
15. Visualizar en iPhone y web.

RoomPlan, Firestore, USDZ y RealityKit nativo quedan fuera de esta task y del
MVP.

## Criterios
- Un escaneo real del iPhone 14 funciona de extremo a extremo.
- El usuario no necesita tomar fotos manualmente.
- La API no permanece bloqueada durante COLMAP.
- El resultado indica método, fuente de escala y estado métrico.

## Alcance

La 016 no añade un pipeline nuevo: **conecta** lo ya construido y lo **demuestra** de extremo a
extremo. Salvo el paso 11, todos los pasos los implementaron tasks anteriores; la 016 aporta (a) la prueba
automatizada de que encajan, (b) el paso 11 en la app, y (c) el runbook para el escaneo real.

| Paso | Lo implementa | Evidencia automatizada de la 016 |
|---|---|---|
| 1 Crear sesión | 006d (`POST /scans`) | `test_integration_e2e` |
| 2 Referencia / "Hacerlo después" | 006a/006d | idem (`PUT /metric-reference`, `check`) |
| 3 `ARSession` única | 003 | **solo iPhone** |
| 4 Selección de frames | 005 | **solo iPhone** (la prueba usa frames sintéticos con pose ARKit) |
| 5 Subida por lotes | 006d | idem (lotes de 10, multipart como la app) |
| 6 Crear job | 007 | idem (responde en < 1 s) |
| 7 COLMAP | 008 | idem (**COLMAP real**, SfM; sin MVS por falta de CUDA) |
| 8 Open3D | 009 | idem |
| 9 Escala | 006c | idem (referencia ArUco real → `aruco_scan` / `validated`) |
| 10 Planos y dimensiones | 009 | idem |
| 11 Registrar referencias reales | **016** (app iOS) | `test_ios_contract` + `test_integration_e2e` |
| 12 Mediciones / error | 010 | idem |
| 13 Modelos | 011 | idem |
| 14 Publicar en R2 | 012b | idem (`boto3` real contra `moto`) |
| 15 Visualizar | 013/014/015 | suite web y E2E de Chromium |

### Caso de uso nuevo: registrar `M_real` desde la app iOS

Lo introduce explícitamente esta task (la 015 dejó el visor de solo lectura y no se amplió el CORS).

- **Caso de uso:** tras terminar un escaneo, el usuario mide una dimensión con cinta o medidor láser y
  la registra en la pantalla de resultado nativa ("Registrar M_real" / "Cambiar M_real" en cada
  medición). `M_real` es la **referencia de validación**; no es la medición del pipeline ni la
  medición libre del visor.
- **Contrato:** el existente, sin endpoints nuevos: `POST /scans/{scan_id}/measurement-references` con
  `{measurement_id, m_real}` en metros (`note` opcional) → `201 {reference_id, measurement_id, m_real,
  note, created_at}`. Luego la app pide `GET /scans/{scan_id}/measurements`, que ya trae
  `m_real`, `absolute_error_m`, `relative_error_percent` y `error_status`. El backend regenera
  `result.json` en segundo plano y, si está publicado, vuelve a subirlo (la web lo verá al recargar).
- **Permisos:** sin autenticación en el MVP (MVP-SCOPE §6): lo hace la app **nativa** por URLSession en la
  red local de desarrollo, igual que el resto de sus llamadas. **El visor web no puede** (CORS solo
  `GET`); fuera de la red local no se puede registrar.
- **Validación:** la app exige un número finito en `(0, 1000]` m (coma o punto decimal;
  `MRealInput.parseMeters`); el backend exige `m_real > 0` y finito (400 `INVALID_REQUEST`) y un
  `measurement_id` válido; vale el último valor registrado por medición; el error solo se calcula con
  escala métrica (`value_m`): sin ella queda `not_computable_no_metric_scale` y se explica.
- **Sin escalar nada más:** no se edita el área transitable ni la geometría desde ninguna app.

## Implementación

- `backend/tests/synthetic_room.py`: la habitación sintética admite una **referencia ArUco real** (dos
  marcadores `DICT_4X4_50`, lado 0,20 m, separados 1,00 m, dibujados a la resolución de la proyección) y
  un recorrido `integration_walk()` (36 vistas de pared, 8 laterales hacia la referencia y 16 inclinadas
  hacia techo y suelo; COLMAP registra los 56 en un modelo).
- `backend/tests/test_integration_e2e.py`: un "iPhone simulado" recorre el camino de la app contra la API,
  con el worker en paralelo y COLMAP real; ver abajo.
- iOS (`ScanIt/Sources/ScanIt/`): `Networking/ScanItAPIEndpoints.swift` (`addMeasurementReference`),
  `Networking/APIModels.swift` (`MeasurementReferenceResponse`, `MRealInput`),
  `ScanSession/ScanProcessingFlow.swift` (`registerMReal`) y `ScanSession/FlowViews.swift`
  (editor de `M_real` en cada `MeasurementRow`).
- `scripts/run-backend.sh`: arranca API y worker (procesos separados) para el iPhone.

## Validación automatizada

```bash
cd backend && source .venv/bin/activate && python -m pytest                 # incluye test_integration_e2e (~60 s)
python -m pytest -s tests/test_integration_e2e.py                           # muestra M_scan, M_real y error
cd web && npm test && npm run test:e2e
```

`test_integration_e2e.py` (COLMAP real, referencia ArUco real, R2 simulado con `boto3` + `moto`):
- el job termina `COMPLETED`; crear el job responde en < 1 s y mientras COLMAP trabaja la API contesta en
  < 1 s (se consulta cada 0,4 s) y se observa `RECONSTRUCTING`;
- la comprobación previa detecta la referencia (`REFERENCE_DETECTED`) y, tras el job, el escaneo queda
  `aruco_scan` / `VALIDATED` / `validated` y `PUBLISHED`;
- las mediciones recuperan las dimensiones reales de la habitación (paredes de 4 y 5 m, altura 2,5 m) con
  error < 8 % (en la ejecución: 0,04–0,33 %);
- registrar `M_real` calcula el error (absoluto y relativo) y `result.json` se republica con él;
- `GET /models` da URLs prefirmadas con las que se descargan el GLB (se abre con Open3D) y `result.json`
  (método `photogrammetry`, `scale_source`, `metric_status`, unidad `m`, `storage_key` sin URL).

**Interpretación:** con datos sintéticos limpios, poses ARKit perfectas y sin ruido de captura, el error es
mínimo; **no es evidencia de precisión real**. Sirve para probar que las etapas encajan, que la escala por
referencia funciona con un SfM real y que los contratos son coherentes. La nube es la dispersa del SfM
(sin MVS), por eso el umbral configurable `plane_min_inlier_ratio` se bajó a 0,006 en la prueba para
detectar suelo y techo (con MVS denso no haría falta).

## Runbook: escaneo real (en tu máquina)

1. **Entorno:** `docs/development-environment.md` (WSL2, COLMAP, `xtool`). R2 y `SCANIT_VIEWER_ORIGINS`
   (incluye `scanit-viewer://app`) según `docs/tasks/012b-r2-migration.md`.
2. **Backend:** `SCANIT_HOST=0.0.0.0 scripts/run-backend.sh` (API + worker). Fija `SCANIT_API_BASE_URL` en
   `ScanIt/Info.plist` a `http://<IP de la LAN>:8000`.
3. **App:** `scripts/build-viewer.sh` y `cd ScanIt && xtool dev build && xtool dev`.
4. **Imprime los dos marcadores** (`DICT_4X4_50`, IDs 0 y 1, al 100 %), mide su lado y la distancia entre
   centros con regla, y colócalos visibles y separados.
5. **Escanea:** "Nuevo escaneo" → "Usar referencia" con tus medidas → recorrido guiado (sin tomar fotos) →
   "Revisar y enviar" → comprobación de la referencia → subida → procesamiento (varios minutos).
6. **Resultado:** comprueba el estado (`Escala por referencia` / `aproximada` / `Sin escala`), las mediciones
   y "Ver modelo 3D". Mide al menos tres dimensiones con cinta o láser y **regístralas** con "Registrar
   M_real" (esto cubre además el punto de control de MVP-SCOPE §11).
7. **Web:** abre el visor con `?scan=<scan_id>` y comprueba el modelo, las mediciones y el error.

## Pendiente (requiere iPhone y/o infraestructura real)

No se marca como realizado:
- **El criterio principal de la task:** un escaneo real del iPhone 14 de extremo a extremo.
- Captura real con `ARSession` y selección de frames (pasos 3-4), la comprobación de la referencia con
  imágenes reales (impresión, iluminación, desenfoque) y el ajuste de los umbrales provisionales.
- MVS denso (la build local de COLMAP no tiene CUDA) y el comportamiento con paredes lisas y suelo
  incompleto.
- Compilar y ejecutar el Swift (`xtool dev build`, `WKWebView`/iPhone), incluido el editor de `M_real`.
- R2 real, CORS con `Origin: scanit-viewer://app` y la red local iPhone–backend.
- El punto de control de la sección 11 (cinta/láser) y, después, la Task 017.
