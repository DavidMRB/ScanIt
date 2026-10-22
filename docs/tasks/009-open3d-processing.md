# Task 009 — Procesar geometría con Open3D

## Specs
- 05-3d-reconstruction.md
- 06-measurement-and-error.md
- 07-3d-models.md

## Tipo
**MVP / pipeline principal sin LiDAR**

## Objetivo

Procesar la geometría generada por COLMAP para medición y modelos, incluyendo orientación, planos y dimensiones.

## Implementar

- carga;
- limpieza;
- filtrado;
- transformación de coordenadas;
- normalización de unidades;
- aplicación de escala;
- estimación de normales;
- detección de planos;
- identificación de suelo/techo cuando sea posible;
- agrupación de planos de pared;
- detección de intersecciones/esquinas;
- generación/procesamiento de malla;
- exportación intermedia.

## Criterios

- La geometría puede visualizarse.
- La escala aplicada queda registrada.
- El sistema conserva el sistema de coordenadas.
- Las superficies dominantes pueden identificarse en datasets adecuados.
- El resultado puede alimentar la capa de mediciones.
