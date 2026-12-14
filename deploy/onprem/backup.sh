#!/usr/bin/env bash
# Respaldo verificado: PostgreSQL (pg_dump formato custom) + objetos (volumen) + checksums. NO incluye CONNECTIONS_KEK:
# guárdela aparte (gestor de contraseñas / HSM). Uso: ./backup.sh [directorio-destino]   (por defecto ./backups)
set -euo pipefail
cd "$(dirname "$0")"
DEST="${1:-./backups}"; TS="$(date -u +%Y%m%dT%H%M%SZ)"; OUT="$DEST/$TS"; mkdir -p "$OUT"
set -a; . ./.env; set +a
echo "[1/4] PostgreSQL"
docker compose exec -T postgres pg_dump -U workforce -d workforce -Fc > "$OUT/db.dump"
echo "[2/4] Objetos (archivos de la empresa)"
docker run --rm -v workforce_objdata:/data:ro -v "$(cd "$OUT" && pwd)":/out alpine:3.22 tar -C /data -czf /out/objects.tgz .
echo "[3/4] Checksums y manifiesto"
( cd "$OUT" && sha256sum db.dump objects.tgz > SHA256SUMS && printf '{"created":"%s","image_tag":"%s","migrations":"%s"}\n' "$TS" "${IMAGE_TAG:-}" \
  "$(docker compose exec -T postgres psql -U workforce -d workforce -Atc 'select count(*) from schema_migrations' 2>/dev/null || echo '?')" > manifest.json )
echo "[4/4] Verificación: el volcado debe poder leerse y los checksums coincidir"
docker compose exec -T postgres pg_restore -l < "$OUT/db.dump" >/dev/null
( cd "$OUT" && sha256sum -c SHA256SUMS )
echo "OK: $OUT   (guarde también CONNECTIONS_KEK, aparte)"
