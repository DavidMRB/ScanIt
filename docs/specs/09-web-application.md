# Spec 09 — Aplicación web

## Objetivo
Permitir visualizar y explorar modelos 3D generados por cualquiera de los caminos de ScanIt.

## Tecnología
- Three.js
- GLB/glTF

## Funciones
- cargar modelo;
- inspeccionar;
- rotar;
- zoom;
- navegación virtual;
- mostrar dimensiones;
- mostrar error;
- indicar método de reconstrucción;
- indicar estado de calibración.

## Regla de presentación
La interfaz debe diferenciar claramente:

```text
Modelo disponible
vs.
Medición calibrada/validada
```

Un modelo sin calibración puede visualizarse normalmente, pero las mediciones deben mostrar su estado no validado.
