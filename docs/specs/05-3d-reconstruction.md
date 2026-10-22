# Spec 05 — Reconstrucción 3D

## Objetivo

Definir los caminos de reconstrucción y la representación espacial común para habitaciones pequeñas.

## Método principal del desarrollo inicial — COLMAP + Open3D

Para el iPhone 14 estándar sin LiDAR, la reconstrucción fotogramétrica es el método principal.

```text
Images + camera metadata
 ↓
Feature extraction
 ↓
Feature matching
 ↓
Structure from Motion
 ↓
Camera poses
 ↓
Sparse point cloud
 ↓
Multi-View Stereo
 ↓
Dense reconstruction
 ↓
Geometry / mesh
 ↓
Open3D processing
```

COLMAP debe tratar SfM y MVS como etapas separables. La primera prueba de cada integración debe comprobar SfM antes de depender de la reconstrucción densa.

## Restricción de GPU

El equipo objetivo actual tiene una NVIDIA RTX 3050 Laptop GPU con 4 GB de VRAM.

El MVS denso debe ejecutarse con parámetros conservadores y configurables. Si la memoria es insuficiente, COLMAP permite reducir el tamaño máximo de imagen y el número de vistas fuente; estas opciones deben exponerse al worker. La reconstrucción densa no se considera garantizada hasta probar el dataset real.

El entorno WSL2 debe comprobar el acceso a CUDA antes de habilitar MVS como requisito.

## Método opcional — RoomPlan

En hardware compatible:

```text
RoomCaptureSession
 ↓
CapturedRoom
 ↓
Geometría espacial
 ↓
Adaptador ScanIt
```

RoomPlan no es requisito del MVP inicial.

## Escala

COLMAP no debe asumirse como fuente de escala métrica absoluta.

### Referencia ArUco

Cuando una board está presente en las imágenes del mismo escaneo:

```text
COLMAP model
     +
ArUco observations
     ↓
Scale transform
     ↓
Metric model
```

### Escala provisional

Sin board, puede experimentarse con una transformación de similitud entre poses ARKit y poses COLMAP.

Su resultado será `arkit_estimated` y no se considerará validado hasta medir el error.

## Procesamiento geométrico

Open3D podrá utilizarse para:

- limpiar ruido;
- filtrar;
- transformar coordenadas;
- normalizar unidades;
- aplicar escala;
- estimar normales;
- generar/procesar malla;
- preparar exportación.

## Extracción de dimensiones

La extracción de largo, ancho y alto no debe quedar implícita en “limpiar la nube”.

El pipeline deberá intentar:

1. estimar gravedad/orientación;
2. detectar planos;
3. separar suelo, techo y paredes;
4. agrupar planos de pared;
5. detectar intersecciones/esquinas;
6. derivar dimensiones a partir de superficies o segmentos concretos.

En habitaciones no rectangulares se conservarán varias dimensiones en lugar de forzar una caja única.

## Sistemas de coordenadas

Antes de exportar:

- definir origen;
- definir eje vertical;
- definir unidades;
- convertir de coordenadas COLMAP/OpenCV/ARKit a la representación común;
- convertir posteriormente a glTF/USD según corresponda.

## Representación común

El resultado debe exponer:

- geometría;
- escala;
- orientación;
- origen;
- sistema de coordenadas;
- unidades;
- método de reconstrucción;
- fuente de escala;
- estado métrico;
- calidad.
