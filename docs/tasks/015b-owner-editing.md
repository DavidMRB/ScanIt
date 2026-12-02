# Task 015b — Autorizar la edición de un escaneo

El backend reutiliza la clave Ed25519 registrada al crear el escaneo. Para
escaneos anteriores, la administración local puede registrar una clave de
edición una sola vez, sin conceder permiso de borrado.

La web solicita en `POST /scans/{scan_id}/edit-sessions` un QR con el
identificador de una solicitud y un permiso que conserva en memoria. El QR
solo contiene `scanit-edit-v1:<scan_id>:<session_id>`. El iPhone de origen
confirma con autenticación local y envía la firma de
`scanit-edit-v1\n<scan_id>\n<session_id>` a `POST .../edit-sessions/{session_id}/approve`.
La web consulta `GET .../edit-sessions/{session_id}` con su permiso hasta que se
aprueba. El permiso tiene caducidad, está vinculado al escaneo y el servidor
almacena su hash. El navegador lo envía como `Authorization: Bearer` al guardar.
La web usa conexión HTTPS o loopback HTTP. Las solicitudes firmadas del
iPhone no transmiten la clave privada. La API de procesamiento se mantiene en red local.

La pantalla Inicio ofrece «Autorizar edición web» para aprobar el QR de un
escaneo vinculado aunque ese escaneo no esté en el historial local de iOS. La
app usa el backend configurado y valida la firma contra la clave registrada
para el `scan_id`; no importa el modelo a «Mis escaneos».

El iPhone puede seguir guardando acabados mediante una firma que vincula el
escaneo y el SHA-256 del cuerpo de la petición a un identificador de un solo
uso y una fecha. El backend exige una autorización válida para guardar los
acabados y la distribución. Los cambios compartidos se leen sin permiso de
edición.

## Validación

- `backend/.venv/bin/python -m pytest -p no:cacheprovider -q backend/tests/test_edit_auth.py backend/tests/test_finish_design.py backend/tests/test_cors.py`: 9 pruebas aprobadas.
- `cd web && npm test`: 170 pruebas aprobadas antes de añadir la distribución.
- `cd ScanIt && APPIMAGE_EXTRACT_AND_RUN=1 xtool dev build`: compiló el lector
  QR y la confirmación local. Queda pendiente probar Face ID y la cámara en
  un iPhone físico. La autorización no usa la GPU ni R2.

## Vincular un escaneo anterior

En la pantalla Inicio del iPhone, abre «Seguridad del dispositivo» y pulsa
«Copiar clave pública del iPhone». También se puede copiar desde «Autorizar
web» al abrir un escaneo. Esto funciona antes de crear escaneos: genera la
clave Ed25519 si aún no existe y conserva su clave privada en el llavero del
dispositivo. En el equipo que ejecuta el backend, con los datos de ese servidor
configurados, ejecuta:

```bash
cd backend
.venv/bin/python -m scanit.edit_auth ID_DEL_ESCANEO 'CLAVE_PUBLICA'
```

El comando registra la clave de edición. Si el escaneo ya tiene propietario,
rechaza el cambio.
