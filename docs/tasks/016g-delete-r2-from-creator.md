# Task 016g — Borrado de Cloudflare desde el iPhone de origen

Un escaneo nuevo puede registrar la clave pública Ed25519 del iPhone al
crearse. Su clave privada queda en un ítem del llavero no migrable. El
backend autoriza el borrado únicamente con una solicitud firmada por esa
clave. Las fichas anteriores carecen de ese permiso y siguen siendo legibles.

El PIN de seis dígitos es opcional, por escaneo y local al iPhone. Se ofrece
al terminar o desde Mis escaneos. Una vez configurado se exige para el
borrado. El llavero guarda la comprobación derivada y el bloqueo persistente
por intentos fallidos. El PIN y la clave privada no viajan a la API.

El borrado afecta a los dos objetos de R2. Conserva los JPEG, los resultados
en disco y la ficha local. Si queda incompleto, se bloquea la emisión de
URLs nuevas y se devuelve un error explícito. El usuario puede reintentar.
El borrado se comprueba con almacenamiento simulado.

## Validación

- `backend/.venv/bin/python -m pytest -p no:cacheprovider -q backend/tests/test_cloud_deletion.py backend/tests/test_publication.py -k 'not no_secrets_in_the_repository'`: 39 pruebas pasaron. Se comprobaron la firma de otro dispositivo, expiración, repetición, escaneos anteriores, conservación de la captura y reintento tras un borrado parcial.
- La prueba excluida también se ejecutó. Falla por el archivo preexistente `web/.env.local`.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build`: compilación correcta.
- Queda por probar el llavero y el bloqueo del PIN en un iPhone físico. Las pruebas de borrado usaron almacenamiento simulado. Esta tarea no usa la GPU.
