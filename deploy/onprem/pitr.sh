#!/usr/bin/env bash
# Recuperación a un punto en el tiempo (PITR) con archivado de WAL al almacenamiento de objetos.
#   ./pitr.sh enable                      configura archive_mode + archive_command (WAL al bucket wfai-wal, vía mc) y reinicia PostgreSQL
#   ./pitr.sh base                        toma una copia base (pg_basebackup) y la sube junto a los WAL
# La restauración a un instante (recovery_target_time) es un procedimiento guiado: docs/onprem/respaldo.md. NO se ha ejercitado en CI.
# Requiere el contenedor `mc` (MinIO client) contra su S3; el bucket y las credenciales son las de .env (S3_ACCESS_KEY / S3_SECRET_KEY).
set -euo pipefail
cd "$(dirname "$0")"; set -a; . ./.env; set +a
BUCKET="${WAL_BUCKET:-wfai-wal}"; NET="workforce_internal"
mc() { docker run --rm --network "$NET" -e MC_HOST_s3="http://${S3_ACCESS_KEY}:${S3_SECRET_KEY}@objects:9000" -v "${PWD}/.pitr:/work" minio/mc:RELEASE.2024-10-02T08-27-28Z "$@"; }
mkdir -p .pitr
case "${1:-}" in
  enable)
    mc mb --ignore-existing "s3/$BUCKET"
    docker compose exec -T postgres psql -U workforce -d postgres -c "ALTER SYSTEM SET wal_level='replica'" -c "ALTER SYSTEM SET archive_mode='on'" \
      -c "ALTER SYSTEM SET archive_timeout='60'" \
      -c "ALTER SYSTEM SET archive_command='test ! -f /wal-archive/%f && cp %p /wal-archive/%f'"
    echo "Monte un volumen /wal-archive en postgres y sincronícelo al bucket con: docker compose --profile pitr up -d wal-sync (ver docs/onprem/respaldo.md)."
    docker compose restart postgres ;;
  base)
    TS="$(date -u +%Y%m%dT%H%M%SZ)"
    docker compose exec -T postgres sh -c 'pg_basebackup -U workforce -D /tmp/base -Ft -z -X fetch -c fast && tar -C /tmp -cf - base' > ".pitr/base-$TS.tar"
    mc cp "/work/base-$TS.tar" "s3/$BUCKET/base/"; echo "Copia base: base-$TS.tar" ;;
  *) sed -n 2,8p "$0"; exit 2 ;;
esac
