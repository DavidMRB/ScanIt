# Web

Visor Three.js del MVP. Debe cargar `model.glb` y `result.json` desde Cloudflare R2
(bucket privado) mediante las URLs prefirmadas que devuelve `GET /scans/{scan_id}/models`,
y mostrar claramente el estado métrico de las mediciones.
