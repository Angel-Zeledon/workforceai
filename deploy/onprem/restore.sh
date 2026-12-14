#!/usr/bin/env bash
# Restaura un respaldo de backup.sh. DESTRUCTIVO: reemplaza la base y los objetos actuales. Pide confirmación escrita.
# Uso: ./restore.sh ./backups/<fecha> [--yes]     (use --verify-only para solo comprobar el respaldo sin tocar nada)
set -euo pipefail
cd "$(dirname "$0")"
SRC="${1:?Uso: ./restore.sh <directorio-de-respaldo> [--yes|--verify-only]}"; MODE="${2:-}"
( cd "$SRC" && sha256sum -c SHA256SUMS ) || { echo "El respaldo está dañado o fue modificado: no se restaura."; exit 1; }
docker run --rm -i postgres:16.6-alpine pg_restore -l < "$SRC/db.dump" >/dev/null || { echo "El volcado no se puede leer."; exit 1; }
[ "$MODE" = "--verify-only" ] && { echo "Respaldo verificado."; exit 0; }
if [ "$MODE" != "--yes" ]; then read -r -p "Esto REEMPLAZA los datos actuales. Escriba RESTAURAR para continuar: " a; [ "$a" = "RESTAURAR" ] || exit 1; fi
docker compose stop backend runtime frontend
docker compose exec -T postgres psql -U workforce -d postgres -c "DROP DATABASE IF EXISTS workforce_restore" -c "CREATE DATABASE workforce_restore"
docker compose exec -T postgres pg_restore -U workforce -d workforce_restore --no-owner < "$SRC/db.dump"
docker compose exec -T postgres psql -U workforce -d postgres -c "DROP DATABASE workforce" -c "ALTER DATABASE workforce_restore RENAME TO workforce"
docker run --rm -v workforce_objdata:/data -v "$(cd "$SRC" && pwd)":/in:ro alpine:3.22 sh -c 'rm -rf /data/* && tar -C /data -xzf /in/objects.tgz'
docker compose up -d
echo "Restaurado. Compruebe:  docker compose exec backend server ctl doctor"
