# Spec 07 — Modelos 3D

## Objetivo
Generar una representación 3D navegable para la fotogrametría del MVP.

## Fuentes
El modelo puede provenir de:
- fotogrametría COLMAP + Open3D.

La capa de visualización no debe depender de un único origen.

## Formatos
- GLB/glTF para web y para el visor Three.js dentro de `WKWebView`.

## Conversión
La malla fotogramétrica se convierte a GLB. USDZ y RealityKit nativo quedan
fuera del MVP.

## Propiedades que deben preservarse
- escala;
- orientación;
- sistema de coordenadas;
- unidades;
- geometría;
- origen;
- método de origen;
- `scale_source`;
- estado métrico.

## Texturas
En fotogrametría pueden existir texturas cuando el pipeline las genere con
calidad suficiente, pero no son necesarias para completar el MVP.

## Navegación
El modelo debe permitir:
- inspección;
- rotación;
- zoom;
- recorrido virtual;
- consulta de mediciones.

La existencia del modelo no implica que las mediciones estén validadas.
