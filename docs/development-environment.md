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

## Estado verificado

Verificado en WSL2 Ubuntu 26.04:

- Python 3.14.4;
- `pip` 26.2.2 dentro de `backend/.venv`;
- FastAPI 0.159.1;
- OpenCV contrib 5.0.0.93 con `cv2.aruco`;
- Open3D 0.20.0;
- COLMAP 3.12.6;
- `nvidia-smi` ve una NVIDIA RTX 3050 Laptop GPU con 4096 MiB.

La build de COLMAP instalada desde Ubuntu se identifica como `without CUDA`.
Por tanto, la GPU es visible para WSL2, pero esta instalación de COLMAP no
puede utilizarla para MVS. El MVP debe poder ejecutar COLMAP en CPU o instalar
posteriormente una build con CUDA verificada.

`xtool` 1.22.2 está instalado y el Darwin SDK de xtool está presente. La
compilación de `ScanIt/` todavía falla porque el entorno no expone un compilador
Swift cuya versión pueda obtener xtool. La compilación y la instalación en
iPhone requieren resolver ese toolchain y probarlas en el dispositivo.
