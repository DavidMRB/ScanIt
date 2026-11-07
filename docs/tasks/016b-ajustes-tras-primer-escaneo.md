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

## Ampliación: habitación cerrada y modos del modelo (2026-11-04)

Tras el primer modelo denso (`Escaneo_2.png`: texturas correctas, pero paredes y techo con huecos y sin forma de
habitación) el usuario pidió, y se confirmó: vista por defecto solo con la **estructura**; dos opciones más
(**detalle** y **ambos**, más lentas); y paredes que se cierren por **intersección de planos** para que la
habitación quede completa (suelo, techo y todas las paredes).

- **Causa de los huecos:** las paredes lisas y blancas casi no dan puntos (ni con MVS) y Poisson solo
  reconstruye donde hay puntos. La geometría ya detectaba suelo, techo y paredes (`geometry.json`), pero el GLB
  solo exportaba la malla.
- **Envolvente cerrada** (`backend/scanit/shell.py`, `geometry.py`): fusiona planos duplicados, une las paredes por
  intersección en un polígono cerrado (también cóncavo, p. ej. en L), cierra los lados que faltan con paredes
  perpendiculares a las opuestas y suelo/techo con la forma del polígono. Lo inferido lleva `inferred: true` y las
  mediciones asociadas pasan a confianza baja. Techo ausente: se infiere de la parte alta de la nube y se avisa
  (`CEILING_INFERRED`); esto **sustituye** al comportamiento anterior (avisar sin inventar). Con
  `shell_enabled = False` o menos de `shell_min_walls` paredes se conserva el comportamiento anterior.
- **Orientación de paredes:** el interior se decide por dónde hay puntos de suelo/techo junto a la pared (solo
  existen dentro de la habitación) y no solo por la cámara más cercana, que fallaba en habitaciones cóncavas.
- **Modos** (`export.py`, `colmap.py`, `worker.py`): GLB con un nodo por capa (`structure`, `detail`); la estructura usa
  material de una sola cara (se ve desde dentro). `structure` no ejecuta MVS ni Poisson. App: selector en
  `ReviewView`. Visor: interruptor Estructura/Detalle/Ambos; las mediciones por toque ignoran la capa oculta.
- **Comprobación con datos reales** (`scan-18c14ea3bf53`, 99 imágenes registradas, sin escala; plano cenital y render
  de la estructura, sin ver todavía el visor): las tres nubes dan una habitación **cerrada** de 4-5 paredes, pero la
  forma depende de la nube porque la detección de planos es inestable en esta habitación (muebles en la zona oeste):

  | Nube | Puntos (tras limpiar) | Paredes (observadas + inferidas) | Apoyo de suelo / techo | Observación |
  |---|---|---|---|---|
  | Dispersa (SfM) | 10 019 (6 356) | 3 + 1 | 1 756 / 234 | La pared inferida sale inclinada y deja fuera parte de los puntos |
  | Densa ligera (MVS 500 px, solo fotométrico) | 121 985 (28 788) | 3 + 2 | 4 814 / 2 178 | Pentágono: el plano oeste se parte; MVS en 8,6 min (+0,2 de fusión) |
  | Densa completa (MVS 1000 px + geométrico) | 218 059 (27 007) | 3 + 1 | 5 137 / 1 758 | Cuadrilátero más limpio; MVS en 40,5 min |

  Conclusión provisional: la nube dispersa da la estructura menos fiable. Una regularización de direcciones
  (paredes casi ortogonales → ejes dominantes) y mejor cobertura de captura (opción B) probablemente pesan más que la
  densidad de la nube; ninguna de las dos está implementada.
- **Escaneo_3 y referencia del usuario** (habitación ≈ 12 × 12 pasos; alto 12 pasos de un lado y 10 del otro): la
  estructura con nube dispersa no era fiel (paredes de 10,3 a 18,3; esquinas de 72° a 117°; la pared inferida quedaba a
  la mitad). Se añadió la **alineación a ejes** como interruptor opcional de la app (`align_walls`, apagado por defecto;
  ver `development-environment.md`): esquinas a 90° y relación 1,24 (1,08 con la nube densa). **No resuelve** el techo
  inclinado: el modelo solo tiene techo plano (a la altura mayor), y es probable que `PLANES_IGNORED` sean sus dos mitades.
- **Cierre abrupto de Open3D (intermitente, sin causa conocida):** 3 veces en ~15 ejecuciones de pruebas, siempre en el
  mismo punto de `libOpen3D.so` y en un hilo de la librería; no se reproduce a demanda (8 + 6 + 5 ejecuciones limpias).
  Si ocurre en el worker, el job queda `WORKER_INTERRUPTED` y se puede reintentar. Pendiente de capturar con el rastro
  de Python completo.
- **No verificado:** la calidad de los planos con la nube **dispersa** (modo `structure`) en escaneos reales; el
  resultado en el visor y en el iPhone; el tiempo real de `structure`; la reconstrucción de habitaciones con
  paredes inclinadas, columnas o huecos interiores (fuera de la envolvente); `PLANES_IGNORED` sigue ignorando
  planos inclinados.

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
