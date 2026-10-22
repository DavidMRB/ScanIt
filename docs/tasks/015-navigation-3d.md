# Task 015 — Navegación 3D

## Specs
- 07-3d-models.md
- 09-web-application.md

## Tipo
**MVP / navegación**

## Objetivo
Convertir el visor en una experiencia navegable para inspeccionar la habitación y consultar mediciones.

## Implementar
### Web
- modo inspección;
- modo recorrido;
- límites básicos.

### iPhone
- modo inspección;
- navegación virtual básica.

### Medición
- puntos;
- líneas;
- etiquetas;
- valores;
- error;
- estado calibrado/no calibrado.

## Criterios
- El usuario puede explorar virtualmente la habitación.
- Las mediciones pueden relacionarse con el modelo.
- El visor no depende del método de reconstrucción.

## Alcance acordado

La 015 se construye **sobre el visor de las Tasks 013/014** (mismo código, mismo flujo `GET
/models` → URL prefirmada → GLB y `result.json`); no hay un segundo visor ni un segundo flujo
de datos, y no cambia ni el almacenamiento R2 ni el contrato de artefactos.

- **Web:** modos Inspección, Recorrido y Medir, límites básicos, mediciones del resultado sobre
  el modelo.
- **iPhone:** la app carga ese mismo visor en el `WKWebView` (Task 014), así que recibe los tres
  modos, el joystick táctil y las mediciones sin cambios en Swift. No se tocó el código nativo.
- **De Tasks posteriores:** el registro de `M_real` desde el visor y cualquier edición. Registrar
  `M_real` exige un `POST` al backend, y el CORS aprobado es solo `GET`; el visor muestra el error
  de las mediciones que ya tienen `m_real` en `result.json`, pero no lo registra (ver "Decisiones").
  La 016 es la integración extremo a extremo y la 017 la validación.

## Implementación (`web/src/`)

- `measurements.js`: normaliza `result.measurements` (las que genera `build_measurements` y
  completa `apply_references`: `value`, `unit`, `metric_status`, `points`, `m_real`,
  `absolute_error_m`, `relative_error_percent`, `error_status`, `warnings`). Descarta lo que no cumple
  el contrato; un estado desconocido se trata como "sin escala". Textos: `4.000 m`,
  `2.500 m (aprox.)`, `2.500 u.a. (sin escala)` y `M_real … · error … (…%)`; con `M_real` pero sin
  escala, "el error no se puede calcular sin escala métrica". El visor no recalcula errores del backend.
- `overlay.js` (`MeasurementOverlay`): por cada medición con extremos, una línea y dos puntos
  (colores por estado: verde = escala por referencia, ámbar = aproximada, rojo = sin escala; visibles a
  través de las paredes) y una etiqueta DOM con su valor, proyectada en cada fotograma y escrita con
  `textContent`. Seleccionar resalta una y atenúa el resto; se pueden ocultar todas.
- `navigation.js`: lógica pura y probada.
  - `WalkLimits`: el recorrido se limita al **suelo detectado** (`spatial_result.surfaces[floor]`) con un
    margen del 3 % de la extensión; sin suelo, al recinto `bounds`. Un movimiento contra una pared se
    desliza o se detiene. El punto de partida es transitable (centroide o el punto más alejado de las
    paredes, útil en habitaciones en L).
  - `WalkController`: primera persona; WASD/flechas, arrastrar para mirar (inclinación ±80°) y un eje
    virtual. Altura de los ojos: 1,6 m con escala métrica; sin escala, el 64 % de la altura de la
    habitación (nunca sobre el techo). Velocidad relativa al tamaño (6 s para cruzar la habitación).
    Valen con o sin escala porque nada es absoluto salvo los 1,6 m, que solo se usan en `m`.
- `viewer.js`: `setMode('inspect'|'walk'|'measure')`, límites de inspección (el objetivo de la
  órbita no sale del recinto ampliado un 25 %), `setNavigation`, `onFrame`, `focusOn`. Al entrar en
  recorrido se guarda la vista de inspección y al salir se restaura. "Reencuadrar" en recorrido vuelve al
  punto de partida.
- `measureTool.js` (`PointMeasureTool`): toque/clic en dos puntos del modelo (rayo sobre malla o nube).
  Se "imanta" a la esquina detectada (`measurement_points`) más cercana en pantalla (18 px). Un arrastre
  (órbita) o un toque largo no miden. La distancia se calcula en las unidades del modelo y se presenta
  con su estado: `m` con escala por referencia, `m (aprox.)` con escala aproximada, `u.a. (sin escala)` sin
  escala; **nunca** metros sin escala. No se guarda ni se registra.
- `navigationUi.js`: botones de modo (`aria-pressed`), joystick táctil, barra de medición, lista de
  mediciones con su estado, error y advertencias, y "Ver en el modelo". Se activa al cargar el modelo y se
  alimenta del `result.json` que el visor ya descarga con la URL prefirmada; si `result.json` falla, los
  modos siguen disponibles con límites por defecto (caja del modelo) y la medición se trata como sin escala.
- `app.js`, `style.css`: integración y estilos (hoja plegable en móvil/embebido, joystick, barra de
  medición, etiquetas, `safe-area`).

## Decisiones

- **Mediciones del backend vs. del usuario.** Las mediciones del resultado vienen del backend (con su
  error); la herramienta de puntos mide en cliente y no tiene identificador, por lo que no se puede
  asociar a `M_real` (el contrato asocia `m_real` por `measurement_id`, y los puntos libres no tienen id).
- **Registrar `M_real` desde el visor: no incluido.** Requiere `POST /measurement-references` y
  ampliar el CORS (hoy solo `GET`, decisión aprobada). Queda pendiente de aprobación explícita.
- **Sin cambios en backend ni en Swift.** `GET /models`, `result.json`, `spatial_result` y las
  mediciones ya contienen todo lo necesario.

## Limitaciones

- El recorrido usa el suelo detectado; si el suelo es incompleto o convexificado (limitación de la Task
  009), el área transitable lo será también. No hay colisión con muebles ni con el techo.
- Sin escala, la altura de los ojos es una proporción, no 1,6 m.
- La medición libre mide sobre la superficie visible (rayo); en nubes dispersas puede no acertar un punto.
- Las mediciones del backend con `points = null` (la altura) están solo en la lista, no sobre el modelo.
- Las limitaciones de 013/014 siguen (visor fuera de la red local, URLs renovadas al descargar).

## Validación

```bash
cd backend && source .venv/bin/activate && python -m pytest        # 140 pruebas
cd web && npm test                                                  # 147 pruebas (Vitest + jsdom)
cd web && npm run test:e2e                                          # 23 pruebas en Chromium (WebGL, táctil, CSP)
cd web && python ../web/tests/fixtures/make_fixtures.py             # (con el venv del backend) regenera los fixtures
```

Los fixtures (`web/tests/fixtures/`) los genera `make_fixtures.py` con el código real del backend
(`write_glb`, `build_measurements`, `apply_references`): `result-validated.json`,
`result-approximate.json` y `result-unscaled.json` incluyen `spatial_result` y mediciones con error.

Verificado: pruebas de normalización y formato de mediciones (validadas, aproximadas, sin escala,
con y sin `M_real`, contrato inválido), límites (polígono, habitación en L, deslizamiento, margen,
partida transitable), movimiento (teclado, joystick, giro, velocidad, no atravesar paredes tras 40 s de
avance), modos y restauración de la vista, límites de la órbita, selección y superposición (proyección,
ocultación, HTML no interpretado, liberación), herramienta de medición (imán, toque frente a arrastre,
escala/aproximada/sin escala, nube de puntos) y la interfaz (estados de los modos, lista, joystick, errores,
modo embebido). E2E en Chromium con WebGL: etiquetas dentro de la vista y con su valor, lista con estado y
error, ocultar/resaltar, sin escala en u.a., recorrido con teclado que cambia la vista y no sale de la
habitación, giro, medir con dos clics y con dos toques, medir sin escala, joystick táctil, y todo ello bajo la
CSP de la app sin violaciones.

**Pendiente en tu máquina (iPhone y R2 reales), sin marcar como realizado:**

1. Las mismas validaciones de la 014: `scripts/build-viewer.sh` + `xtool dev build`, ejecución en `WKWebView`,
   flujo contra R2 con credenciales y CORS con `Origin: scanit-viewer://app`.
2. En iPhone real: joystick y gestos con dedos de verdad, medición por toque, rendimiento con un GLB real
   y legibilidad de etiquetas y hoja.
3. Recorrer y medir un escaneo **real** (paredes lisas, suelo incompleto) y comprobar que los límites del
   recorrido y las esquinas imantadas se comportan.
4. El punto de control de la sección 11 (`M_real` con cinta o láser) sigue pendiente.
