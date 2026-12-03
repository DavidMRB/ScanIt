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

## Altura de ojos en Recorrido

El visor compartido por web y iPhone permite fijar la altura de ojos en
centímetros sobre el piso del modelo cuando existe escala métrica y una
superficie de suelo. Aplicar un valor cambia solo la altura de la cámara.
Arrastrar gira la mirada desde el sitio actual y el teclado o el joystick
desplazan horizontalmente. El visor indica si la escala es aproximada o el
suelo fue inferido. El ajuste vive en el visor durante la carga del modelo.

## Cota de altura de la habitación

El visor muestra la altura de `result.json` con una línea vertical entre
el suelo y el techo, su etiqueta y la opción «Ver en el modelo». En modelos
guardados cuya medición carece de extremos, el visor obtiene la posición de
las superficies de `spatial_result` y conserva el valor y el estado métricos
publicados. La medida sigue disponible en el panel cuando faltan superficies
aptas para dibujar la línea.

## Acabados de Estructura

En Estructura y Ambos, el visor permite elegir una superficie del modelo, aplicar
una textura de material y ajustar su color con controles de espectro y tonalidad.
Cada superficie se ajusta por separado y permite volver a su material original.
Si hay fotos proyectadas, se conservan como base de las superficies sin editar.
La geometría, las cotas y los artefactos publicados son la base de solo lectura.
El navegador y el iPhone guardan los acabados por escaneo en cada dispositivo.

«Guardar acabados» comparte el diseño editable del escaneo entre web y iPhone
mediante el backend local. Si otro visor guardó una revisión más nueva, se
informa del conflicto y se conservan las ediciones actuales en el visor hasta
que el usuario decida recargar. Las preferencias anteriores del dispositivo
sirven como punto de partida si el escaneo todavía no tiene un diseño guardado.

«Exportar GLB» descarga una copia con los materiales aplicados a la vista de
Estructura o Ambos. Incluye las capas visibles del modelo con sus texturas y
deja disponible el escaneo original. El iPhone ofrece guardar o compartir la copia.

## Regla de presentación
La interfaz debe diferenciar claramente:

```text
Modelo disponible
vs.
Medición calibrada/validada
```

Un modelo sin calibración puede visualizarse normalmente, pero las mediciones deben mostrar su estado no validado.
