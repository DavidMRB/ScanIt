# Task 016d — Continuar la captura tras un fallo de orientación

La revisión iOS envía los frames al backend local y solicita el procesamiento.
El worker comprueba la orientación en SfM (Task 016c). Si responde
`GRAVITY_INCONSISTENT`, iOS muestra la discrepancia y permite elegir entre
añadir tomas y dejar de intentarlo. La aprobación de SfM continúa el
procesamiento solicitado con las poses del mismo job.

Al continuar se reanuda la sesión ARKit pausada, con su mismo origen y sus
JPEG anteriores. El selector conserva la cobertura acumulada y aplica sus
cupos configurados por pasada, con un cupo nuevo para tomas adicionales.
El usuario puede volver a comprobar cuando haya al menos una toma nueva y
repetir este ciclo hasta que obtenga un modelo o decida salir.

Se conserva el `scan_id` y se envían solo los frames pendientes con el API
existente. El job fallido queda en el historial. Tras la subida, se crea
otro job para el conjunto actualizado. Ante un error de red se recupera ese
nuevo job si ya existe. Los ajustes de la revisión se conservan como
selección inicial para el reintento.
