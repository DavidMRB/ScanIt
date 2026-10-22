# Criterios de aceptación del MVP

Cada task debe demostrar al menos:

1. compilación o arranque del componente afectado;
2. prueba automatizada cuando el comportamiento sea verificable sin iPhone o
   GPU;
3. comandos que debe ejecutar el usuario para las partes no verificables por
   el agente;
4. errores explícitos para entradas inválidas;
5. ausencia de características de fase 2.

El MVP completo requiere además una sesión real de iPhone 14 que produzca
frames, job, `model.glb` y `result.json`; que la referencia ArUco se detecte
cuando está presente; y que las mediciones distingan entre `validated`,
`approximate` y `unscaled`.
