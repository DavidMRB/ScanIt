# ScanIt — Especificación de Arquitectura del Sistema

**Documento:** 00-system-architecture  
**Versión:** 4.0  
**Estado:** Arquitectura del MVP  
**Proyecto:** ScanIt

> Este documento describe la arquitectura del MVP vigente. RoomPlan,
> Firestore, USDZ y RealityKit nativo que aparezcan en secciones históricas o
> de extensibilidad son fase 2 y no deben implementarse ahora. En caso de
> conflicto, prevalece `docs/MVP-SCOPE.md`.

---

## 1. Propósito

ScanIt es una plataforma de escaneo 3D orientada a la reconstrucción de espacios interiores pequeños, obtención de dimensiones métricas y evaluación del error de medición.

El desarrollo y la validación inicial se realizarán con un iPhone 14 estándar sin LiDAR. Por ello, el camino **ARKit + captura de imágenes + COLMAP + Open3D** es el pipeline principal del MVP.

RoomPlan no se invoca en el MVP. Su posible integración queda para fase 2.

El objetivo no es únicamente generar un modelo 3D, sino construir un flujo reproducible de:

**referencia métrica opcional → captura guiada → reconstrucción → escala → medición → comparación → error → modelo navegable.**

---

## 2. Objetivos del sistema

ScanIt deberá:

1. Permitir escanear habitaciones y espacios interiores pequeños.
2. Guiar al usuario durante un recorrido de captura.
3. Capturar automáticamente frames útiles sin exigir fotografías manuales una por una.
4. Utilizar `ARSession` como fuente principal de imágenes y tracking en dispositivos sin LiDAR.
5. Utilizar COLMAP + Open3D para reconstrucción fotogramétrica.
6. Permitir escala métrica mediante una referencia física ArUco presente en las imágenes del mismo escaneo.
7. Permitir posponer la referencia métrica, dejando claro que las mediciones serán aproximadas/no validadas.
8. Mantener una vía experimental de escala provisional basada en ARKit + COLMAP, sin tratarla como validada antes de medir su error.
9. Obtener mediciones de longitud, ancho, altura y otras dimensiones útiles.
10. Calcular error absoluto y relativo frente a referencias reales.
11. Generar modelos GLB navegables.
12. Permitir visualización en iPhone mediante `WKWebView` y en web.
13. Persistir localmente estados, resultados y artefactos de procesamiento.
14. Publicar GLB y `result.json` en Cloudflare R2 (bucket privado).
15. Ejecutar reconstrucciones largas mediante trabajos asíncronos.
16. Validar experimentalmente precisión, robustez y repetibilidad.

---

## 3. Alcance y principios

### 3.1 Espacio objetivo

El MVP está orientado a habitaciones y espacios interiores pequeños. La prioridad geométrica son paredes, esquinas, suelo y techo cuando resulte necesario para el modelo.

No se exige reconocimiento semántico completo de muebles, puertas o ventanas en el MVP.

### 3.2 Compatibilidad

El sistema debe ser **capability-driven**:

```text
¿RoomPlan está disponible?
        /                          Sí                      No
      ↓                       ↓
 RoomPlan + ARKit      ARSession + captura propia
      │                       │
      └───────────┬───────────┘
                  ↓
          Representación
             espacial
```

El iPhone 14 estándar es el hardware de desarrollo inicial y debe funcionar por el camino sin LiDAR.

### 3.3 Principio de captura

La guía de usuario es un recorrido continuo. ScanIt indica qué zona enfocar y cómo desplazarse. La aplicación obtiene la imagen desde `ARFrame.capturedImage` y conserva junto a ella la pose, intrínsecos y metadatos de ARKit.

No se deben mantener dos sesiones de captura de cámara independientes para obtener el preview y las imágenes del escaneo. `ARSession` es la fuente de captura del camino fotogramétrico.

### 3.4 Principio métrico

La reconstrucción visual y la medición validada son conceptos distintos.

COLMAP no debe considerarse una fuente de escala métrica absoluta. La escala validada de un escaneo fotogramétrico se obtiene mediante una referencia física presente en las imágenes de ese mismo escaneo.

Una board configurada en una sesión anterior puede conservar su **definición** (por ejemplo, `board_id`, dimensiones conocidas), pero no suponer una escala reutilizable entre reconstrucciones.

### 3.5 Principio de trazabilidad

Cada `SpatialResult` debe registrar:

- fuente de escala;
- estado de calibración/referencia;
- método de reconstrucción;
- sistema de coordenadas;
- unidades;
- parámetros relevantes;
- calidad y advertencias.

---

## 4. Pipeline principal de desarrollo — sin LiDAR

```text
iPhone 14
   ↓
ARSession
   ↓
ARFrame.capturedImage + pose + intrínsecos
   ↓
Recorrido guiado
   ↓
Selección automática de frames
   ↓
Upload por lotes / reanudable
   ↓
Job de procesamiento
   ↓
COLMAP
   ├── SfM
   └── MVS si el entorno GPU lo permite
   ↓
Open3D
   ↓
Escala / referencia ArUco
   ↓
Alineación con gravedad + planos
   ↓
Mediciones
   ↓
Error
   ↓
GLB
   ↓
Web / iPhone
```

---

## 5. Captura guiada

La guía debe llevar al usuario por las zonas necesarias:

- pared actual;
- transición hacia la siguiente pared;
- esquinas;
- suelo;
- techo cuando sea necesario;
- zonas con cobertura insuficiente.

La guía utilizará heurísticas de tracking, movimiento, calidad de imagen y cobertura. La cobertura se tratará como una **heurística de captura**, no como una medición física.

---

## 6. RoomPlan (fase 2)

RoomPlan no se invoca ni se implementa en el MVP. Esta sección conserva la
dirección futura para evitar perder contexto, pero no forma parte del pipeline
actual.

---

## 7. Referencia métrica y escala

### 7.1 Referencia por escaneo

Para obtener escala métrica validable en el camino fotogramétrico:

```text
Usuario coloca Calibration Board en la habitación
        ↓
La board aparece durante el recorrido
        ↓
ARSession captura imágenes que contienen la board
        ↓
Backend detecta ArUco
        ↓
Triangulación / estimación de la referencia
        ↓
Estimación de escala de ESTA reconstrucción
        ↓
Validación de consistencia
```

La board debe aparecer en suficientes imágenes y, cuando sea posible, desde distintas posiciones/ángulos. Para espacios grandes dentro del alcance experimental pueden utilizarse varias referencias separadas.

Una board pequeña y muy cercana no debe extrapolarse ingenuamente a varios metros. El protocolo de validación debe medir el efecto de distancia, orientación y distribución espacial de las referencias.

### 7.2 Escala provisional sin board

Sin referencia física, el pipeline puede experimentar con una transformación de similitud entre las poses de cámara recuperadas por COLMAP y las poses de ARKit almacenadas con los frames.

Esto puede proporcionar:

- escala provisional;
- orientación respecto a gravedad;
- una inicialización útil para geometría.

No debe etiquetarse como medición validada hasta demostrar experimentalmente su error.

### 7.3 `scale_source`

Cada resultado debe registrar una fuente explícita, por ejemplo:

```text
aruco_scan
arkit_estimated
unscaled
roomplan_native
```

La lista puede evolucionar durante la implementación, pero nunca debe quedar implícita.

---

## 8. Representación espacial común

```text
SpatialResult
 ├── capture_method: photogrammetry
 ├── geometry
 ├── scale
 ├── orientation
 ├── coordinate_system
 ├── units
 ├── scale_source
 ├── calibration_status
 ├── quality
 └── artifacts
```

Las capas de medición y visualización no deben acoplarse a COLMAP.

---

## 9. Dimensiones de la habitación

Open3D no se considera por sí solo un detector de largo/ancho/alto.

El procesamiento geométrico debe incluir, cuando la reconstrucción lo permita:

1. estimación de la orientación respecto a gravedad;
2. detección de superficies dominantes;
3. identificación de suelo y posibles planos de techo;
4. detección y agrupación de planos de pared;
5. estimación de intersecciones/esquinas;
6. derivación de dimensiones a partir de segmentos o superficies concretas.

Para habitaciones no rectangulares, el sistema no debe inventar un único “largo” y “ancho”. Debe poder representar dimensiones asociadas a paredes, segmentos, diagonales o puntos seleccionados.

Los ejes de COLMAP/OpenCV, ARKit y glTF deben normalizarse explícitamente
antes de exportar. Las unidades internas del resultado métrico serán metros.

---

## 10. Mediciones y error

```text
M_scan
M_real
   ↓
E_abs = |M_scan - M_real|
   ↓
E_% = |M_scan - M_real| / M_real × 100
```

La referencia real debe quedar trazada a una fuente física o a un protocolo de validación.

Sin referencia de escala validada, las mediciones se muestran como aproximadas/no validadas.

---

## 11. Estados

El estado de calibración/referencia y el estado de procesamiento son independientes.

### `calibration_status`

```text
NOT_REQUIRED
PENDING_REFERENCE
REFERENCE_DETECTED
VALIDATED
UNCALIBRATED
INVALID
```

### `processing_status`

```text
QUEUED
RECONSTRUCTING
SCALING
MEASURING
CONVERTING
COMPLETED
FAILED
```

`CREATED`, `CAPTURING`, `REVIEWING` y `UPLOADING` son estados de UX de iOS.
`processing_status` solo usa los estados del worker. La subida final se
representa con `publication_status`.

No se debe usar `CALIBRATION_PENDING` o `CALIBRATED` como estados de procesamiento.

---

## 12. Procesamiento asíncrono

COLMAP y Open3D pueden tardar significativamente más que una solicitud HTTP normal.

Por ello:

```text
POST /scans/{id}/process
        ↓
crear Job
        ↓
QUEUED
        ↓
Worker
        ↓
RECONSTRUCTING → SCALING → MEASURING → CONVERTING
        ↓
COMPLETED / FAILED
```

La API no debe mantener una conexión HTTP abierta durante toda la reconstrucción.

Para el MVP local se podrá utilizar un `JobStore` sencillo y un worker separado; la abstracción debe permitir sustituirlo posteriormente por una cola más robusta.

---

## 13. Persistencia y trazabilidad

Conservar cuando corresponda:

- identificador de sesión;
- dispositivo/capacidades relevantes;
- método de captura;
- frames aceptados y metadatos;
- poses ARKit;
- intrínsecos por frame;
- definición y observaciones de la board;
- fuente de escala;
- parámetros de procesamiento;
- estados;
- mediciones;
- referencias reales;
- errores;
- artefactos GLB;
- logs.

---

## 14. Arquitectura de módulos

### iOS

```text
ScanSession
 ├── MetricReference
 ├── CaptureGuidance
 ├── ARCapture
 ├── Networking
 └── Viewer
```

### Backend

```text
API
 ├── scans
 ├── capture ingestion
 ├── jobs
 ├── reconstruction
 ├── metric reference
 ├── geometry
 ├── measurements
 ├── model generation
 └── persistence
```

---

## 15. Tecnologías

| Área | Tecnología |
|---|---|
| iOS | Swift / SwiftUI |
| Captura + tracking | ARKit / ARSession |
| Fotogrametría | COLMAP |
| Geometría | Open3D |
| Detección métrica | OpenCV + ArUco en backend |
| Backend | Python + FastAPI |
| Persistencia local | SQLite + disco |
| Publicación final | Cloudflare R2 (bucket privado, URLs prefirmadas) |
| Web | Three.js |
| Modelo web | GLB/glTF |
| Modelo iPhone | GLB en `WKWebView` |

No se utilizará una `AVCaptureSession` independiente para la captura principal del escaneo. Si posteriormente se necesita una capacidad específica de AVFoundation, deberá documentarse como una integración controlada con ARKit.

El proyecto se desarrolla inicialmente en Windows + WSL2 + xtool.

---

## 16. Requisitos del entorno de procesamiento

El equipo actual de desarrollo es:

- GPU: NVIDIA GeForce RTX 3050 Laptop GPU, 4 GB VRAM;
- RAM: 32 GB;
- CPU: Intel Core i5 de 12.ª generación.

La RTX 3050 permite plantear un camino CUDA en WSL2, pero **4 GB de VRAM es una restricción importante para MVS/dense reconstruction**. El pipeline debe ser configurable para reducir consumo de memoria, por ejemplo limitando tamaño máximo de imagen y número de imágenes fuente en PatchMatch cuando sea necesario.

La disponibilidad de CUDA en WSL2 debe comprobarse en el entorno real antes de considerar el MVS denso como garantizado.

La arquitectura no debe depender de que toda reconstrucción densa quepa en 4 GB. Si el dataset excede la memoria disponible, el worker debe poder reducir parámetros, fallar de forma explícita o activar una estrategia alternativa.

---

## 17. Estrategia de desarrollo

1. Preparar entorno iOS y procesamiento.
2. Crear aplicación iOS.
3. Implementar captura `ARSession`.
4. Implementar recorrido guiado y selección automática de frames.
5. Implementar 006a, 006b, 006c y 006d para referencia métrica y flujo iOS.
6. Crear backend FastAPI y `JobStore`/worker.
7. Implementar el flujo iOS de subida y seguimiento del job.
8. Integrar COLMAP y comprobar primero SfM.
9. Integrar MVS/dense reconstruction con parámetros compatibles con la GPU disponible.
10. Integrar Open3D.
11. Implementar alineación, planos y dimensiones.
12. Implementar mediciones, referencias reales y error.
13. Validar el punto de control métrico.
14. Generar modelos GLB.
15. Integrar el almacenamiento de objetos (Cloudflare R2).
16. Crear visor web.
17. Crear visor iPhone con `WKWebView`.
18. Implementar navegación 3D.
19. Integrar extremo a extremo.
20. Validar cuantitativamente.

No se exige realizar todavía un spike independiente antes de comenzar la implementación. La viabilidad de cada etapa debe comprobarse al ejecutarla, y el rendimiento/precisión se documentará durante la validación.

---

## 18. Criterios de éxito del MVP inicial

El primer MVP se considera funcional cuando un iPhone 14 estándar puede:

1. iniciar un escaneo;
2. guiar al usuario por una habitación pequeña;
3. capturar automáticamente frames útiles desde ARKit;
4. conservar poses e intrínsecos necesarios;
5. cargar el dataset de forma robusta;
6. ejecutar SfM con COLMAP;
7. ejecutar MVS cuando los recursos disponibles lo permitan;
8. procesar geometría con Open3D;
9. aplicar escala por referencia ArUco presente en el escaneo cuando corresponda;
10. producir dimensiones de superficies/segmentos definidos;
11. producir mediciones y error cuando exista referencia real;
12. producir un modelo 3D navegable;
13. mostrar claramente si el resultado está calibrado/validado, aproximado o sin escala;
14. ejecutar trabajos largos sin bloquear la API.

La precisión objetivo no se fijará arbitrariamente en esta arquitectura. Se establecerá a partir de validación experimental.

---

## 19. Extensibilidad futura: RoomPlan

RoomPlan podrá añadirse en fase 2 mediante un adaptador de resultados, sin
alterar el contrato del MVP. No se detecta ni se invoca en la implementación
actual.

---

## 20. Riesgos

- paredes lisas o poco texturadas pueden dificultar matching;
- movimiento rápido puede producir frames inservibles;
- ARKit puede perder tracking;
- COLMAP puede no registrar todas las imágenes;
- 4 GB de VRAM pueden limitar MVS denso;
- la escala ArUco depende de que la referencia aparezca en el escaneo;
- una referencia pequeña y cercana puede introducir error al extrapolar distancias grandes;
- las poses ARKit y COLMAP requieren una transformación de coordenadas coherente;
- los ejes y unidades deben normalizarse antes de exportar;
- un modelo visualmente correcto no garantiza medidas correctas;
- RoomPlan no debe asumirse disponible en todos los dispositivos.

---

## 21. Principio final

**ScanIt debe ocultar la complejidad técnica al usuario sin ocultar las limitaciones métricas.**

El usuario recibe un recorrido guiado sencillo; el sistema se encarga de captura, reconstrucción y procesamiento; y cada resultado indica explícitamente su fuente de escala y si las mediciones están calibradas y validadas.
