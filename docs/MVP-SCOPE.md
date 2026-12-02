# ScanIt — Alcance del MVP

**Versión:** 1.5 · **Fecha:** 2026-10-22 · **Estado:** vigente
**Ubicación sugerida en el repositorio:** `docs/MVP-SCOPE.md`

**Cambios en 1.5:** el almacenamiento de artefactos pasa de Firebase Storage a
**Cloudflare R2** (bucket privado, URLs prefirmadas bajo demanda); la Task 012 se
implementó por error contra Firebase y se corrigió en la 012b.
**Cambios en 1.4:** contratos normalizados, 006 dividida en 006a/006b/006c/006d
y flujo iOS de subida separado.

---

## 1. Precedencia

Este documento **prevalece** sobre el README, las specs (00–11) y las tasks (001–017).
Si algo se contradice, manda este documento. Todo lo que no figure como "dentro del MVP" es **fase 2** y no debe implementarse.

---

## 2. Objetivo del MVP

Con un iPhone 14 estándar (sin LiDAR) se puede:

1. escanear una habitación pequeña mediante un recorrido guiado;
2. escalarla con una referencia física (ArUco) presente en el mismo escaneo;
3. generar un modelo 3D de esa habitación;
4. obtener mediciones y calcular su error frente a medidas reales;
5. ver y navegar el modelo **desde la app iOS** y **desde una página web**, con las mediciones y su estado métrico visibles;
6. alojar los modelos finales en **Cloudflare R2** (bucket privado), desde donde los cargan la app y la web mediante URLs prefirmadas.

---

## 3. Criterio de éxito

El MVP está terminado cuando, con un escaneo real hecho con el iPhone 14:

- [ ] la app guía el recorrido y selecciona los frames sin que el usuario tome fotos manualmente;
- [ ] la app permite usar la referencia ArUco o elegir "Hacerlo después";
- [ ] antes de cerrar el escaneo, la app confirma si la referencia apareció suficientes veces;
- [ ] los frames se suben al backend local y se crea un job de procesamiento sin bloquear la API durante COLMAP;
- [ ] el backend detecta la referencia, aplica la escala de ese escaneo y produce un GLB;
- [ ] al terminar el job, el backend sube el GLB y un `result.json` a Cloudflare R2;
- [ ] el resultado indica método, fuente de escala (`scale_source`) y estado métrico;
- [ ] se pueden obtener mediciones (puntos seleccionados, paredes o segmentos, altura, diagonales);
- [ ] se puede registrar una medida real (`M_real`) y ver el error absoluto y relativo;
- [ ] sin referencia válida, las mediciones se muestran como aproximadas o sin escala, nunca como validadas;
- [ ] el modelo, cargado desde Cloudflare R2, se puede **orbitar y recorrer** dentro de la app y desde un navegador de escritorio, con las mediciones visibles.

No se fija un umbral de precisión en la arquitectura. Se establece con los datos del punto de control de la sección 11.

---

## 4. Dentro del MVP

- Captura guiada con una única `ARSession` en iPhone 14 (iOS 17 como mínimo). Por frame: imagen (`capturedImage`), timestamp, pose, intrínsecos y estado de tracking.
- Selección automática de frames (calidad, movimiento, separación, cobertura heurística).
- Flujo de referencia métrica: instrucciones de impresión y colocación, "usar referencia" o "Hacerlo después".
- Comprobación previa de la referencia antes de cerrar el escaneo (ver sección 6).
- Subida por lotes y reanudable al backend local.
- Backend FastAPI + worker separado + `JobStore` en SQLite. Archivos en disco local.
- Alojamiento en Cloudflare R2 (bucket privado, API S3-compatible): al terminar el job, el backend sube por escaneo el GLB y un `result.json` (método, `scale_source`, estado métrico, mediciones y error). La app y el visor web los descargan mediante URLs prefirmadas que genera el backend bajo demanda.
- Detección ArUco en el backend con OpenCV; asociación de observaciones con frames y poses; estimación y validación de escala por escaneo.
- COLMAP: SfM siempre; MVS con parámetros conservadores para 4 GB de VRAM, con fallo explícito o reducción de parámetros si no alcanza.
- Open3D: limpieza, orientación según gravedad, aplicación de escala, detección de suelo, techo y paredes, esquinas y dimensiones, malla o nube con color, exportación a GLB.
- Capa de mediciones: distancias, paredes o segmentos, altura, diagonales, registro de `M_real`, error absoluto y relativo.
- Visor Three.js con inspección, recorrido y herramienta de medición, usado en la web y en la app iOS (`WKWebView`).
- Consulta del estado del procesamiento desde la app.
- Edición web de la distribución de muebles básicos y autorización local de cambios por escaneo con el iPhone de origen. El iPhone puede consultar y recorrer la distribución guardada. Sin cuentas de usuario.

---

## 5. Fuera del MVP (fase 2)

*Supuesto vigente: confirmar si alguno de estos puntos también entra.*

- Firestore, y el almacenamiento de frames y artefactos intermedios en Storage. En el MVP solo se alojan el GLB y `result.json`.
- RoomPlan, detección de capacidades y representación común con RoomPlan.
- USDZ y visor nativo RealityKit.
- Texturizado completo de la malla.
- Protocolo de validación formal con umbrales de aceptación.
- Autenticación con cuentas de usuario y despliegue en la nube.

---

## 6. Decisiones del MVP

| Tema | Decisión |
|---|---|
| Visor | Un único visor Three.js. En iOS se carga dentro de un `WKWebView`. |
| Formato de salida | Solo GLB. Sin USDZ. |
| Persistencia | Disco local + SQLite como fuente de verdad del procesamiento. Cloudflare R2 aloja el GLB y `result.json` finales. Sin Firestore ni otros servicios de base de datos remota. |
| Escala | Por referencia ArUco presente en las imágenes del **mismo escaneo** (`aruco_scan`). Sin referencia: `arkit_estimated` (experimental) o `unscaled`. Nunca se reutiliza la escala de otro escaneo. |
| Referencia física | Al menos dos marcadores o boards separados por una distancia conocida (ajustable). El usuario registra el tamaño impreso real, medido con regla, y se imprime al 100 %. El tipo de board (ArUco o ChArUco) y el diccionario se deciden en la Task 006a. |
| Comprobación previa | Antes de cerrar el escaneo, la app envía un subconjunto de frames al backend, que responde si la referencia aparece en suficientes frames y desde distintos ángulos. Si no, la app pide repetir. |
| Altura | Si se solicita altura, el techo (o una arista vertical suelo-techo) es requisito de captura. |
| Habitaciones no rectangulares | Dimensiones por pared o segmento. No se fuerza un único "largo" y "ancho". |
| Estados | `calibration_status` y `processing_status` son independientes. `publication_status` registra el almacenamiento (R2) y `metric_status` se deriva (sección 7). |
| Etiquetas en la interfaz | "Escala por referencia", "Escala aproximada" y "Sin escala". No usar "validado" como sinónimo de preciso. |
| Seguridad | Sin autenticación de usuarios. La API de procesamiento solo se expone en la red local de desarrollo, nunca a internet. Los modelos finales viven en un bucket R2 **privado**: no hay URL pública permanente; el acceso es por URLs prefirmadas de solo lectura que caducan y se generan bajo demanda (contienen interiores de viviendas, así que no se comparten). |
| Credenciales de R2 | Claves de acceso solo en el backend, mediante variables de entorno (`SCANIT_R2_*`); nunca en el repositorio, la app iOS ni el visor web. |
| Carga de modelos | La app y el visor cargan el GLB y `result.json` desde R2 con URLs prefirmadas que obtienen del backend (`GET /models`, que devuelve `storage_key` y una URL fresca por artefacto). El registro de `M_real` requiere acceso al backend (red local); el backend regenera y vuelve a subir `result.json`. Como las URLs las firma el backend, un visor fuera de la red local necesita alcanzarlo (o recibir una URL ya firmada). La Task 013 deja la URL del backend configurable y documenta la limitación; cómo servir el visor fuera de la red local sigue por decidir. |
| CORS | Configurar CORS del bucket para el origen del visor web. |
| Camino de captura | Siempre fotogrametría. No se invoca RoomPlan. |

---

## 7. Estado métrico derivado

| `scale_source` | `calibration_status` | `metric_status` |
|---|---|---|
| `aruco_scan` | `VALIDATED` | `validated` |
| `aruco_scan` | `REFERENCE_DETECTED` | `approximate` |
| `arkit_estimated` | `UNCALIBRATED` | `approximate` |
| `unscaled` | `UNCALIBRATED` o `PENDING_REFERENCE` | `unscaled` |
| cualquiera | `INVALID` | `unscaled`, con advertencia |

En el MVP, `VALIDATED` significa que la referencia cumplió criterios provisionales de consistencia (número mínimo de observaciones, error de reproyección y coherencia entre marcadores), configurables. **No** significa precisión demostrada. La precisión se informa con el error medido contra `M_real`. En JSON, la medida se llama `m_real`.

---

## 8. Estado de cada task en el MVP

| Task | Estado | Notas |
|---|---|---|
| 001 Entorno | **Dentro** | Puerta go/no-go. Ver sección 10. |
| 002 Proyecto iOS | **Dentro (parcial)** | Incluye `MetricReference`. Sin `RoomPlanCapture`. |
| 003 Captura ARSession | **Dentro** | |
| 004 Capacidades y RoomPlan | **Fase 2** | No implementar. |
| 005 Guía y selección de frames | **Dentro** | Incluye guiar hacia la referencia y hacia el techo cuando se pida altura. La guía hacia la referencia es un aviso fijo (iOS no detecta ArUco); la confirmación llega con la comprobación previa (006b). |
| 006 Referencia ArUco | **Dentro, dividida en cuatro** | **006a** (iOS: definición de la board, instrucciones y flujo de referencia). **006b** (backend: detección y comprobación previa). **006c** (backend: estimación de escala y estado métrico). **006d** (iOS: revisión, subida, creación y seguimiento del job; requiere 003, 005, 006a y 007). |
| 007 FastAPI y JobStore | **Dentro (parcial)** | Incluye `metric-reference`, `measurements` y `measurement-references`. Sin `roomplan-result`. Los artefactos finales quedan en disco local; la subida a Storage es de la Task 012. |
| 008 COLMAP | **Dentro** | |
| 009 Open3D | **Dentro** | Completa: orientación, escala, planos, esquinas y dimensiones, malla. |
| 010 Mediciones y error | **Dentro** | Sin adaptador RoomPlan. |
| 011 Generación de modelos | **Dentro (parcial)** | Solo GLB. Debe preservar escala, orientación, unidades, `scale_source` y estado métrico. Se genera junto con `result.json`. |
| 012 / 012b Almacenamiento (R2) | **Dentro (parcial)** | Cloudflare R2 privado: subida del GLB y `result.json` al terminar el job (invocada por el worker), rutas, URLs prefirmadas bajo demanda y CORS. Sin frames ni artefactos intermedios. |
| 013 Visor Three.js | **Dentro** | Con panel de mediciones, error y estado métrico. Carga desde la URL de Storage. |
| 014 Visor iPhone | **Dentro, reinterpretada** | `WKWebView` con el visor web, con controles táctiles y mediciones. |
| 015 Navegación 3D | **Dentro** | Inspección, recorrido y medición compartidos por web e iOS. |
| 016 Integración | **Dentro** | Flujo de la sección 3. |
| 017 Validación | **Dentro (versión ligera)** | Punto de control de la sección 11. Sin umbrales formales. |

---

## 9. Reglas de trabajo con la IA

1. Implementar **una task por vez**, en el orden: 001 → 002 → 003 → 005 → 006a → 007 → 006b → 008 → 006c → 009 → 010 → **punto de control (sección 11)** → 006d → 011 → 012 → 013 → 014 → 015 → 016 → 017. La 006d depende de 003, 005, 006a y 007; se coloca después del punto de control porque completa el flujo de integración iOS sin cambiar el pipeline métrico.
2. No implementar nada de la sección 5.
3. Si un dato no está especificado, **preguntar** antes de decidir.
4. La IA no puede probar en el iPhone ni en la GPU. Cada task debe terminar con la lista de comandos que debe ejecutar el usuario y el resultado esperado.
5. Un commit de git por task.
6. Despliegue al iPhone: permitido para builds de desarrollo cuando la task lo requiera. No ejecutar procesos destructivos sobre datos reales sin pedirlo explícitamente. *(Sustituye la regla del README, que contradecía los criterios de las tasks.)*
7. Los valores numéricos iniciales (tamaño máximo de imagen, separación entre frames, número de imágenes fuente, criterios de consistencia de la referencia, etc.) son **ajustables** y deben quedar en configuración, no escritos en el código.
8. Los ejes de ARKit, COLMAP/OpenCV y glTF deben convertirse de forma explícita y documentada. Las unidades internas del resultado métrico son metros.

---

## 10. Riesgos conocidos y puntos de decisión

- **xtool + ARKit (Task 001).** Verificar que xtool compila e instala en el iPhone una app mínima con ARKit y permiso de cámara. Si falla, el MVP se bloquea.
- **CUDA en WSL2 (Task 001).** Verificar que COLMAP usa la GPU. Si no, correr COLMAP en CPU (más lento) sigue siendo aceptable para el MVP.
- **Referencia pequeña y cercana.** Una board pequeña extrapola mal a varios metros. Por eso se prefieren dos o más marcadores separados.
- **Referencia ausente.** Si la referencia no aparece en las imágenes, no hay escala validada. La comprobación previa existe para evitar subir un escaneo inútil.
- **Paredes lisas y techo.** Pueden producir huecos, fragmentos y fallos en la detección de planos. Probar primero una habitación con textura.
- **MVS con 4 GB de VRAM.** Si la reconstrucción densa no cabe, reducir parámetros o usar una nube de menor densidad. No dejar el job bloqueado.
- **Red local.** El iPhone debe alcanzar el backend en WSL2. Documentar la configuración, incluida la excepción de App Transport Security (HTTP en desarrollo) y el permiso de red local en la app. La descarga del modelo ya no depende de la red local (viene de R2 por HTTPS), pero sí la subida de frames y la consulta del estado del job.
- **Plan y cuotas de Cloudflare R2.** Verificar la tarifa y la capa gratuita vigentes y configurar alertas de uso. El bucket debe quedar con el acceso público desactivado (sin `r2.dev` ni dominio personalizado).
- **Privacidad de los modelos.** Sin autenticación de usuarios, el acceso depende de las URLs prefirmadas (caducan). No publicar ni registrar esas URLs.
- **Licencia de xtool.** Requiere el SDK de Xcode; publicar en App Store exigiría un Mac. Fuera del alcance del MVP.

---

## 11. Punto de control de viabilidad métrica

Después de la Task 010 y **antes** de los visores:

1. Escanear una habitación real con la referencia colocada.
2. Medir con cinta o medidor láser al menos tres distancias (por ejemplo, dos paredes y la altura) y registrarlas como `M_real`.
3. Calcular el error absoluto y relativo con el sistema.
4. Decidir con esos datos: si el error no es tolerable para el uso previsto, revisar el diseño de la referencia (más marcadores, mayor separación, mejor captura) antes de seguir.

---

## 12. Pendiente de definir antes de implementar

Estos documentos cortos aún no existen y deben crearse antes de las tasks que los usan:

1. **Esquema de `SpatialResult`:** campos, sistema de coordenadas, unidades, orientación y cómo se representan superficies y segmentos. Lo consumen las tasks 009, 010 y 011.
2. **Formato del paquete de captura:** manifest por frame (archivo, timestamp, pose, intrínsecos, orientación) y convención de ejes entre ARKit y COLMAP.
3. **API mínima:** cuerpos de petición y respuesta de los endpoints dentro del MVP, incluida la comprobación previa de la referencia.
4. **Criterios de aceptación verificables** para cada task dentro del MVP.
5. **Estructura de Storage y reglas de acceso:** rutas por escaneo (por ejemplo `scans/{scan_id}/model.glb` y `scans/{scan_id}/result.json`), esquema de `result.json` y reglas de lectura y escritura.
