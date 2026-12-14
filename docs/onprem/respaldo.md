# Respaldo y restauración

## Qué respaldar

1. **PostgreSQL** (todo el estado), 2. **objetos** (archivos de la empresa en S3), 3. **`CONNECTIONS_KEK`** (¡fuera del
servidor!: sin ella no se descifran las claves guardadas), 4. su archivo de licencia y la configuración (`.env` / values).

## Compose

```bash
deploy/onprem/backup.sh ./backups        # pg_dump -Fc + tar de objetos + SHA256SUMS + manifest.json, y verifica (pg_restore -l, sha256)
deploy/onprem/restore.sh ./backups/<fecha> --verify-only     # comprueba sin tocar nada
deploy/onprem/restore.sh ./backups/<fecha>                   # restaura (pide escribir RESTAURAR)
```

Programe `backup.sh` (cron/systemd) y copie el resultado fuera del servidor. Pruebe la restauración periódicamente.

## Kubernetes

Use el operador/herramienta de su plataforma de datos (CloudNativePG, Velero, snapshots del almacenamiento) o `pg_dump` contra el
Service de PostgreSQL, y la réplica/versionado de su S3. Con `postgresql.bundled=false` el respaldo es el de su servicio gestionado.

## Recuperación a un punto en el tiempo (PITR)

`deploy/onprem/pitr.sh enable` activa `archive_mode` y el archivado de WAL a un volumen que `wal-sync` (perfil `pitr`) copia al bucket
`wfai-wal`; `pitr.sh base` toma una copia base. Para recuperar a un instante: restaure la copia base en una base nueva, coloque los
WAL y arranque con `recovery_target_time='2027-03-01 09:30:00+00'` y `recovery_target_action='promote'` (procedimiento estándar de
PostgreSQL). **Estado: los scripts de activación y copia base están escritos; la restauración a un instante es un procedimiento
guiado que no se ha automatizado ni ejercitado en CI.**

## Simulacro de desastre (recomendado trimestral)

1. `backup.sh` en producción. 2. Restaure en un entorno aparte con `restore.sh`. 3. `server ctl doctor`. 4. Entre con una cuenta y
compruebe que abre un archivo reciente y que las conexiones guardadas funcionan (requiere la KEK). 5. Anote el tiempo total (su RTO).
