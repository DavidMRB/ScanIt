# Task 010 — Mediciones, referencias reales y error

## Specs
- 06-measurement-and-error.md
- 05-3d-reconstruction.md

## Tipo
**MVP / medición**

## Objetivo

Implementar una capa de medición independiente del método de reconstrucción y permitir comparar contra medidas físicas reales.

## Implementar

- selección de puntos/superficies;
- distancias;
- dimensiones de paredes/segmentos;
- altura;
- diagonales;
- registro de `M_real`;
- error absoluto;
- error relativo;
- `scale_source`;
- `calibration_status`;
- confianza/estado de calidad;

## Referencia real

Crear una estructura para que el usuario o protocolo de validación registre una medida física conocida antes de calcular error.

## Fórmulas

```text
E_abs = |M_scan - M_real|
E_% = |M_scan - M_real| / M_real × 100
```

## Criterios

- Las fórmulas son reproducibles.
- Un resultado sin escala validada se marca como no validado.
- Una referencia real queda asociada a la medición.
- Los resultados consumen la geometría fotogramétrica del MVP.
