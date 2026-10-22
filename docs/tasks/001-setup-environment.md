# Task 001 — Preparar entorno

## Specs
- 00-system-architecture.md
- 01-ios-application.md
- 04-backend-processing.md

## Tipo
**MVP / base**

## Objetivo

Preparar el entorno concreto de desarrollo para iOS y para el procesamiento fotogramétrico en Windows + WSL2.

## Entorno objetivo

Hardware conocido:

- Windows + WSL2;
- Ubuntu dentro de WSL2;
- CPU Intel Core i5 de 12.ª generación;
- 32 GB RAM;
- NVIDIA RTX 3050 Laptop GPU, 4 GB VRAM;
- iPhone 14 estándar;
- Swift + xtool.

## Implementar / comprobar

### iOS
- Swift/SwiftUI;
- toolchain iOS mediante xtool;
- ARKit disponible en el SDK;
- compilación para el dispositivo objetivo;
- conexión de desarrollo mediante el entorno ya configurado.

### Backend
- Python;
- FastAPI como dependencia disponible;
- OpenCV;
- ArUco;
- Open3D;
- COLMAP.

### GPU
Comprobar desde WSL2:

```bash
nvidia-smi
```

También se comprueba que COLMAP está instalado y ejecuta una prueba mínima de
disponibilidad/extracción de features. La limitación de la build actual de
COLMAP (`without CUDA`) queda documentada.

No asumir que tener una RTX 3050 en Windows significa automáticamente que COLMAP ve la GPU dentro de WSL2.

### Procesamiento
Task 001 no requiere ejecutar matching completo, SfM, MVS ni ajustar parámetros
de procesamiento. Esas validaciones corresponden a las tareas posteriores del
pipeline.

## Red y desarrollo

Documentar cómo el backend local se expone al iPhone durante las pruebas. No asumir que `localhost` dentro de WSL2 es automáticamente accesible desde el iPhone.

La configuración concreta de red debe quedar en una nota de desarrollo del proyecto.

## Criterios

- El proyecto iOS compila.
- FastAPI está instalado y disponible en el entorno virtual para las tareas
  posteriores de backend.
- `nvidia-smi` funciona dentro de WSL2 o se documenta el bloqueo.
- COLMAP ejecuta una prueba mínima.
- La limitación de la build actual de COLMAP (`without CUDA`) queda
  documentada.
- Open3D y OpenCV + ArUco importan correctamente.
- RoomPlan se trata como capacidad opcional, no como requisito del entorno inicial.
