# Entorno de desarrollo

El código del proyecto vive en WSL2, bajo el repositorio actual. Ejecutar
Python, FastAPI, COLMAP, Open3D y el tooling de Three.js desde WSL, no desde
`/mnt/c`, para evitar problemas de rendimiento, permisos y rutas.

El iPhone debe alcanzar la IP de Windows/WSL configurada para el backend. No
asumir que `localhost` de WSL es accesible desde el dispositivo. La dirección,
el puerto, ATS y el permiso de red local deben configurarse solo para
desarrollo y documentarse cuando se verifique el entorno.

Comprobaciones requeridas:

```bash
nvidia-smi
python --version
colmap -h
```

Las credenciales de Firebase se suministran mediante variables de entorno o un
archivo local ignorado por git.
