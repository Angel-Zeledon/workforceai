# Actualización y vuelta atrás

## Antes

1. Respaldo verificado (`backup.sh`) y `server ctl doctor` sin fallos. 2. Revise las notas de la versión y, en instalaciones aisladas,
el SBOM y la lista de cambios que muestra `import-bundle.sh stage`. 3. Compruebe que su licencia cubre la versión (si es perpetua:
«mantenimiento hasta» posterior a la fecha de la versión).

## Actualizar

* **Helm**: `helm upgrade workforce deploy/helm/workforce --reuse-values --set global.imageTag=1.1.0 --atomic --timeout 15m`.
* **Compose**: `IMAGE_TAG=1.1.0 docker compose up -d` (tras cargar las imágenes).
* **Sin conexión**: `import-bundle.sh stage …` y luego `approve <versión>` (aprobación explícita de un administrador).

Las migraciones de base de datos corren **hacia adelante** automáticamente al arrancar el backend (tabla `schema_migrations`); el despliegue continuo del chart usa `maxUnavailable: 0`.

## Vuelta atrás

* Las migraciones solo avanzan: **el plan de vuelta atrás fiable es el respaldo previo a la actualización**:
  1. Si la versión nueva falla antes de aceptar tráfico, `helm rollback workforce` / reponer `IMAGE_TAG` anterior: el esquema nuevo
     sigue siendo compatible con la versión anterior (cambios aditivos).
  2. Si ya se escribió con la versión nueva y necesita volver completamente: restaure el respaldo previo a la actualización
     (`restore.sh`) con la imagen anterior; se pierden los datos posteriores al respaldo.
* Nunca elimine `schema_migrations` ni ejecute `down` a mano en producción sin respaldo.
