# Task 016b — Ajustes tras el primer intento de escaneo real

> Correcciones dentro de la Task 016 (integración). Decisiones confirmadas por el
> usuario el 2026-10-29.

## Problemas observados en el iPhone

1. La subida fallaba: ningún escaneo llegó al backend.
2. La captura mostraba `wall_0` … `wall_7` en una habitación de 4 paredes.
3. No había forma de obtener la hoja imprimible de los marcadores ArUco.
4. "Usar referencia" abría la misma pantalla de captura que "Hacerlo después".

## Diagnóstico

1. Cuatro bloqueos de red, ninguno en el código: la IP del `Info.plist` era la del
   adaptador Ethernet, desconectado en ese momento; `uvicorn` escuchaba solo en
   `127.0.0.1`; WSL2 en modo NAT sin reenvío de puertos; y la red Wi‑Fi del PC como
   "Pública" (firewall bloqueando entradas). El `.ipa` sí tenía la URL, ATS y el
   permiso de red local.
2. `wall_N` no es una pared: es uno de 8 sectores de orientación de 45° (hacia dónde
   apunta el iPhone). Ver 8 sectores con 4 paredes es lo esperado; la etiqueta
   "paredes" de la interfaz era engañosa.
3. La hoja imprimible estaba pendiente desde la Task 006a.
4. Por diseño del MVP la referencia se captura en el mismo recorrido y iOS no detecta
   ArUco, pero no había ninguna etapa propia. Además, la selección de frames podía
   descartar frames de los marcadores como "zona redundante" (tope de 12 por sector), y
   la comprobación previa tomaba 40 frames repartidos por todo el recorrido, de modo
   que podía dejar fuera casi todos los frames de los marcadores.

## Implementación

- **Red:** `scripts/windows/expose-backend-lan.ps1` (modo `mirrored` de WSL2, reglas
  de firewall solo TCP 8000 y solo redes Privadas, `-SetPrivate`, `-Remove`). Guía en
  `docs/development-environment.md`. La app explica en el error de conexión qué revisar.
- **Hoja ArUco:** `backend/scanit/aruco_sheet.py` genera un PDF vectorial sin
  dependencias nuevas (un marcador por página, lado exacto, zona blanca de una celda,
  marcas de centro, regla de control de 10 cm, papel carta o A4). Endpoint
  `GET /calibration-board/sheet.pdf` (`docs/contracts/api.md`) y CLI
  `python -m scanit.aruco_sheet`. En iOS: "Descargar hoja (PDF)" en la pantalla de
  referencia y menú Compartir (AirPrint, Archivos). En la web: panel "Hoja de
  marcadores ArUco" (oculto dentro de la app). Configuración nueva en `config.py`
  (`calibration_board_*`, `sheet_*`), que debe coincidir con
  `CalibrationBoardDefinition.scanItV1`.
- **Etapa de referencia:** con "Usar referencia", la captura empieza en "Paso 1 de 2 ·
  Captura de los marcadores" (zona `reference`, tope propio `maxReferenceFrames`, sin
  tope por sector, no cuenta para la cobertura) y "Continuar con la habitación" se
  habilita con `minReferenceFrames` frames; sigue "Paso 2 de 2" en la misma
  `ARSession`. La comprobación previa prioriza los frames `reference`
  (`UploadPlanner.referenceCheckFrames`). `FrameSelector.heuristicVersion = 2`.
- **Servidor editable:** `GET /health` en el backend; en la app, el campo "Servidor
  (backend)" de la pantalla de inicio (`ServerSettings`, `ServerSettingsView`) con
  "Probar conexión", "Guardar" y "Restaurar". Se guarda solo la URL en `UserDefaults`;
  `ScanItAPIClient()` la usa antes que el Info.plist, así que también la usan la subida,
  el visor 3D y la descarga del PDF. Solo se admite `http(s)://host[:puerto]`.
- **Sectores:** la interfaz muestra "sector N" y aclara que no son paredes.

Supuestos provisionales y ajustables: `minReferenceFrames = 12`,
`maxReferenceFrames = 40`, papel por defecto carta, lado por defecto 10 cm, margen de
página 10 mm (lado máximo: 13,5 cm en carta y 13,0 cm en A4).

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest -q
python -m scanit.aruco_sheet --marker-side-cm 10 --paper letter -o /tmp/hoja.pdf
cd ../web && npm test
cd ../ScanIt && xtool dev build
```

Esperado: tests del backend y de la web en verde; el PDF tiene 2 páginas y su regla de
control mide 10 cm impresa al 100 %; `xtool dev build` termina sin errores.

En el PC (PowerShell como Administrador) y en el iPhone:

1. `expose-backend-lan.ps1 -SetPrivate`, `wsl --shutdown`, reabrir WSL y
   `SCANIT_HOST=0.0.0.0 scripts/run-backend.sh`.
2. Safari del iPhone: `http://<IP del PC>:8000/docs` carga.
3. App: "Nuevo escaneo" → "Descargar hoja (PDF)" → imprimir al 100 % → medir el lado y
   la separación → "Usar referencia" → Paso 1 (marcadores) → "Continuar con la
   habitación" → Paso 2 → "Revisar y enviar" → la comprobación previa debe encontrar
   los marcadores 0 y 1.

## No verificado

- Nada se ejecutó en el iPhone (captura, etapa de referencia, descarga/AirPrint del
  PDF) ni con la red real (el script de red no se ejecutó: requiere Administrador).
- La impresión real del PDF (escala al 100 %) y la detección en fotos reales.
- "Probar conexión" y el guardado de la URL en el iPhone (incluido el permiso de red local de iOS).
- Los umbrales `minReferenceFrames`/`maxReferenceFrames` no están calibrados con datos.
