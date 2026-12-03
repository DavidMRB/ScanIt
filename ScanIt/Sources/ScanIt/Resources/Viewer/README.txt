Visor Three.js integrado en ScanIt para iOS

Esta carpeta contiene el resultado de compilar web/ para el WKWebView de iOS.
La fuente del visor está en web/src y la plantilla de seguridad en web/native/csp.txt.
El script genera index.html, assets/ y csp.txt. Estos archivos se excluyen de Git.

Primera instalación del repositorio o cambios en el visor

Desde la raíz del repositorio, con Node.js 22.22 o superior, ejecuta:

    scripts/build-viewer.sh

Después compila la app desde ScanIt/. Por ejemplo:

    cd ScanIt
    xtool dev build --ipa

El IPA se genera en ScanIt/xtool/ScanIt.ipa respecto a la raíz. Para instalarlo
en el iPhone, usa una firma válida para el dispositivo. El README raíz y
GUIA-EJECUCION.md describen la firma y la instalación directa con xtool.

Funcionamiento

WKWebView sirve los recursos desde scanit-viewer://app/. Swift especifica la
dirección del backend, el código del escaneo y el modo integrado. Configura
scanit-viewer://app en SCANIT_VIEWER_ORIGINS y en el CORS del bucket privado.
Cambia la dirección del backend desde Inicio, en Servidor (backend).

Si la app avisa que el visor no está incluido, compílalo con el script y
vuelve a generar la app. Si el modelo aparece en web pero no en el iPhone,
revisa la conexión al backend, el permiso de red local y el CORS de ese origen.
