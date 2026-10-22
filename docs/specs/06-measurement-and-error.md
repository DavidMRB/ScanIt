# Spec 06 — Mediciones y error

## Objetivo
Obtener dimensiones de la habitación y cuantificar el error frente a referencias reales, independientemente del método de reconstrucción.

## Mediciones
- longitud de segmentos o paredes;
- ancho cuando la geometría lo justifique;
- altura;
- diagonales cuando sean útiles;
- distancias entre puntos seleccionados por el usuario.

En espacios no rectangulares no se debe asumir automáticamente que “largo” y “ancho” describen toda la geometría. Las dimensiones deben estar asociadas a puntos, segmentos o superficies concretas.

## Fuente de medición

`M_scan` proviene de la representación espacial común:

- `photogrammetry` → geometría COLMAP/Open3D;
- `roomplan` → geometría derivada de `CapturedRoom`.

## Estado métrico

Debe distinguirse entre:

- **validated:** existe una fuente de escala aceptada por el protocolo y el resultado cumple las condiciones de validación;
- **approximate:** existe una escala provisional o una estimación no validada;
- **unscaled:** no existe escala utilizable.

El estado no debe confundirse con el estado de procesamiento.

## Fuente de escala

Registrar explícitamente:

```text
aruco_scan
arkit_estimated
roomplan_native
unscaled
```

## Fórmulas

Error absoluto:

```text
E_abs = |M_scan - M_real|
```

Error relativo:

```text
E_% = |M_scan - M_real| / M_real × 100
```

## Modelo de dato

```json
{
  "type": "length",
  "value_m": 3.17,
  "m_real": 3.20,
  "absolute_error_m": 0.03,
  "relative_error_percent": 0.9375,
  "confidence": "medium",
  "source": "photogrammetry",
  "scale_source": "aruco_scan",
  "metric_status": "validated"
}
```

La confianza no debe representarse como un número arbitrario si la fuente no proporciona tal valor. Puede utilizarse una escala definida por ScanIt.

## Referencia real

La referencia real debe provenir de una medición física, una dimensión conocida de la referencia o un protocolo de validación explícito.

ScanIt debe permitir registrar `M_real` antes de calcular el error. Una referencia real no debe confundirse con la board utilizada para estimar escala.

## Precisión

No se debe prometer un porcentaje fijo de precisión antes de completar la validación experimental.
