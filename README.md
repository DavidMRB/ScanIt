# ScanIt — Documentación de desarrollo

Este repositorio contiene el producto ScanIt: aplicación iOS, backend de
procesamiento, visor web y documentación compartida.

La aplicación Swift está en `ScanIt/`. El backend y el visor web son
componentes hermanos en la raíz del repositorio.

## Orden

0. `docs/MVP-SCOPE.md` — alcance vigente del MVP. **Prevalece sobre todo lo demás**; si una spec o task lo contradice, manda este documento.
1. `docs/specs/00-system-architecture.md` — fuente de verdad arquitectónica.
3. Specs 01–11 — requisitos detallados por subsistema.
4. `docs/contracts/` — contratos compartidos entre iOS, backend y web.
5. `docs/validation/` y `docs/development-environment.md` — validación y
   entorno.
6. Tasks — instrucciones de implementación progresiva.

## Arquitectura actual

El MVP actual implementa un único camino de captura:

- **Camino principal de desarrollo y validación inicial:** iPhone 14 estándar sin LiDAR, mediante `ARSession`, captura guiada de `ARFrame.capturedImage`, poses e intrínsecos de ARKit, reconstrucción fotogramétrica con COLMAP y procesamiento geométrico con Open3D.
RoomPlan queda fuera del MVP y se conserva como documentación de fase 2.

La captura para el usuario es un **recorrido guiado**. ScanIt indica qué zona debe enfocar y cómo desplazarse, mientras selecciona automáticamente los frames útiles. El usuario no debe tomar fotografías una por una.

## Escala y referencia métrica

La referencia métrica no se trata como una calibración reutilizable que escala automáticamente todos los escaneos posteriores.

Para un resultado fotogramétrico validado, la **ScanIt Calibration Board** con marcadores ArUco debe aparecer dentro de las imágenes del mismo escaneo. Puede colocarse en la habitación y capturarse durante el recorrido. El backend detecta las observaciones y estima la escala de esa reconstrucción.

La board puede posponerse. En ese caso el escaneo puede continuar y producir un modelo 3D, pero las mediciones se marcarán como **aproximadas/no validadas**. Una calibración posterior solo puede validar ese escaneo si existe una referencia capturada en sus imágenes; colocar la board después no modifica mágicamente una reconstrucción ya realizada.

Como línea experimental, ScanIt podrá estimar una escala provisional usando poses ARKit y la reconstrucción de COLMAP. Esta estimación no se considera métrica validada hasta que la validación experimental determine su error.

## Regla de trabajo

No implementar una Task ignorando su Spec relacionada.

Flujo:

```text
Architecture → Spec → Task → Implementation → Validation
```

Despliegue al iPhone y procesos sobre datos reales: ver `docs/MVP-SCOPE.md` §9, regla 6.

## Alcance MVP inicial

El primer camino que se desarrollará y validará es el de un iPhone 14 estándar sin LiDAR:

```text
ARSession
   ↓
ARFrame.capturedImage + pose + intrínsecos
   ↓
Recorrido guiado
   ↓
Frames seleccionados automáticamente
   ↓
Upload
   ↓
COLMAP (SfM + MVS cuando el entorno lo permita)
   ↓
Open3D
   ↓
Escala / referencia ArUco
   ↓
Planos + dimensiones
   ↓
Mediciones + error
   ↓
GLB
   ↓
Web + iPhone
```

RoomPlan se incorporará como capacidad opcional en una fase posterior,
reutilizando la misma capa de resultados.
