# Backend

Backend FastAPI del MVP. La implementación sigue los contratos de
`docs/contracts/` y se ejecuta dentro de WSL2.

## Ejecución (desarrollo)

```bash
cd backend
source .venv/bin/activate
pip install -r requirements.txt
# API: usar la IP de la red local que alcanza el iPhone; no exponer a Internet.
uvicorn scanit.app:create_app --factory --host <IP-LAN> --port 8000
# Worker (proceso separado):
python -m scanit.worker
# Tests:
python -m pytest
```

Swagger: `http://<IP-LAN>:8000/docs`. Datos en `backend/data/` (o
`SCANIT_DATA_DIR`): SQLite (`scanit.sqlite3`) y `scans/<scan_id>/frames/`.
Los umbrales están en `scanit/config.py`.
