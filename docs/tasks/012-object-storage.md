# Task 012 — Publicar artefactos en el almacenamiento de objetos (Cloudflare R2)

> **MVP-SCOPE §8:** solo GLB + `result.json`, sin frames. Incluye la subida al
> terminar el job. **Nota histórica:** esta task se implementó por error contra
> Firebase Storage y se corrigió en la [Task 012b](012b-r2-migration.md), que es
> la que describe la implementación vigente.

## Specs
- 08-object-storage.md
- 00-system-architecture.md

## Tipo
**MVP / persistencia**

## Objetivo
Subir los artefactos finales del MVP a Cloudflare R2.

## Implementar
- almacenamiento de objetos S3-compatible (Cloudflare R2), bucket privado;
- rutas `scans/{scan_id}/model.glb` y `scans/{scan_id}/result.json`;
- subida desde el worker al completar el job;
- acceso de lectura mediante URLs prefirmadas bajo demanda y CORS del bucket;
- credenciales mediante variables de entorno.

## Criterios
- Un job completado publica `model.glb` y `result.json`.
- La app y el visor pueden recuperar ambos archivos.
- `result.json` conserva método, fuente de escala y estado métrico.

## Implementación
Ver [012b — Migración a Cloudflare R2](012b-r2-migration.md). Lo que sigue
vigente de la primera implementación: la etapa `publication_stage` del worker, la
abstracción `StorageBackend`, el orden de subida, los estados de publicación
independientes del procesamiento, la republicación de `result.json` al registrar
`m_real` y la CLI de reintento.
