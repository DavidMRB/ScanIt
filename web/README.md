# Visor web de ScanIt

Visor Three.js compartido por el navegador y la app iOS. Abre el modelo de un escaneo publicado, muestra sus cotas y permite inspeccionar el espacio, cambiar acabados y preparar una distribución de muebles.

## Preparar y ejecutar

Requiere Node.js 22.22 o superior y un [backend local](../backend/README.md) en funcionamiento. Desde la raíz del repositorio:

```bash
cd web
cp -n vite.env.example .env.local
npm ci
npm run dev
```

Abre `http://127.0.0.1:5173`. Escribe el código `scan-…` o inclúyelo en la URL como `?scan=<scan_id>`. En `.env.local`, `VITE_SCANIT_API_BASE_URL` define la dirección pública de la API para el cliente y vale `http://127.0.0.1:8000` en el ejemplo. Durante el desarrollo puedes cambiarla para una visita con `?api=<url>`. La compilación de producción usa la configuración indicada al construirla.

Añade el origen exacto del visor a `SCANIT_VIEWER_ORIGINS`. Si alternas entre `localhost` y `127.0.0.1`, configura ambos explícitamente. Después de cambiar los orígenes, reinicia la API y aplica el [CORS del bucket](../GUIA-EJECUCION.md#cors-de-r2-una-vez-o-si-cambias-de-origen).

## Uso del visor

| Opción | Qué permite |
| --- | --- |
| **Inspección** y **Planta** | Girar y encuadrar el modelo, o verlo desde arriba cuando existe una planta. |
| **Recorrido** | Moverse con WASD, flechas o joystick. Con piso métrico, la estatura fija la cámara 15 cm por debajo del valor introducido. |
| **Medir** y **Mediciones** | Medir entre dos puntos, consultar cotas del escaneo y registrar una medida real en metros para una cota existente. |
| **Estructura**, **Detalle** y **Ambos** | Elegir capas cuando el modelo incluye las dos representaciones. **Fotos** aparece cuando la estructura incluye proyección fotográfica. |
| **Acabados** | Elegir colores y texturas por superficie, guardar los cambios y exportar un GLB con el diseño visible. |
| **Muebles** | Colocar y editar piezas del catálogo en el suelo de un modelo con estructura y escala métrica. |

Para guardar en web, usa **Autorizar edición → Mostrar código QR**. Aprueba el código con el iPhone vinculado al escaneo mediante Face ID o el código del dispositivo. La sesión web exige HTTPS o HTTP en loopback. El iPhone puede consultar los muebles guardados y guardar acabados con autorización nativa. Véase la [guía de autorización](../docs/tasks/015b-owner-editing.md).

## Cómo se cargan los datos

1. `GET /scans/{scan_id}/models` devuelve los diseños guardados y los enlaces prefirmados para `model.glb` y `result.json` cuando el modelo está publicado.
2. [assetLoader.js](src/assetLoader.js) verifica el tamaño y, si el contexto ofrece Web Crypto, la huella SHA-256. Si el enlace falla por caducidad o por un error de red, solicita URLs nuevas una vez.
3. [viewer.js](src/viewer.js) carga y representa el modelo. [navigationUi.js](src/navigationUi.js) dibuja las cotas y muestra el estado métrico. La API calcula los errores de las medidas físicas y devuelve el resultado al guardar.
4. Las escrituras de acabados, muebles y medidas reales usan rutas autorizadas de la API local. El bucket entrega los artefactos mediante enlaces temporales de lectura. Consulta el [contrato de API](../docs/contracts/api.md) y el [de almacenamiento](../docs/contracts/storage-and-result.md).

## Modo integrado en iOS

`scripts/build-viewer.sh` copia el visor compilado a los [recursos de la app](../ScanIt/Sources/ScanIt/Resources/Viewer/README.txt). `WKWebView` carga esos recursos en `scanit-viewer://app/` y recibe el backend y el escaneo mediante la configuración inyectada por Swift. El puente maneja estado, miniaturas, cierre, autorización y guardado nativo. La barra superior del iPhone abre el menú lateral y la hoja inferior mantiene visible el botón **Información del modelo** al desplazarse. El joystick se oculta mientras están abiertos el menú o la hoja de información.

## Comandos de desarrollo

```bash
npm run build       # Genera dist/ para el navegador.
npm test            # Pruebas unitarias y de integración.
npm run test:e2e    # Pruebas de navegador con Playwright y Chromium.
```

El modelo se carga completo en memoria. Las medidas sin escala se muestran en unidades arbitrarias; para interpretar medidas en metros revisa el estado métrico y compáralas con una referencia física.
