#!/usr/bin/env bash
# Primera instalación en un servidor (Docker Compose). Genera .env con secretos aleatorios, comprueba lo necesario y levanta todo.
# Uso: ./install.sh ia.suempresa.com [--no-start]
set -euo pipefail
cd "$(dirname "$0")"
DOMAIN="${1:-}"; [ -n "$DOMAIN" ] || { echo "Uso: ./install.sh <dominio> [--no-start]"; exit 2; }
command -v docker >/dev/null || { echo "Falta Docker (>= 24) con el plugin compose."; exit 1; }
docker compose version >/dev/null || { echo "Falta el plugin «docker compose»."; exit 1; }
rand() { openssl rand -hex "$1"; }
if [ -f .env ]; then
  echo ".env ya existe: no se sobrescribe (conserve CONNECTIONS_KEK y las contraseñas)."
else
  cp .env.example .env
  set_kv() { sed -i.bak "s|^$1=.*|$1=$2|" .env && rm -f .env.bak; }
  set_kv DOMAIN "$DOMAIN"
  set_kv POSTGRES_PASSWORD "$(rand 24)"; set_kv REDIS_PASSWORD "$(rand 24)"; set_kv JWT_SECRET "$(rand 32)"
  set_kv RUNTIME_TOKEN "$(rand 24)"; set_kv CONNECTIONS_KEK "$(openssl rand -base64 32)"
  set_kv S3_ACCESS_KEY "$(rand 10)"; set_kv S3_SECRET_KEY "$(rand 20)"; set_kv SANDBOX_TOKEN "$(rand 16)"
  chmod 600 .env
  echo "Se generó .env. GUARDE UNA COPIA de CONNECTIONS_KEK fuera del servidor (gestor de contraseñas): sin ella las claves guardadas no se recuperan."
fi
[ -f tls/server.crt ] && [ -f tls/server.key ] || { echo "Falta el certificado TLS: copie tls/server.crt y tls/server.key (CA corporativa)."; exit 1; }
if [ ! -f license/license.wflic ]; then echo "Aviso: no hay license/license.wflic. El producto arranca en solo lectura hasta subir la licencia en Administración > Licencia."; fi
if [ "${2:-}" = "--no-start" ]; then exit 0; fi
docker compose config -q
docker compose up -d
echo "Listo. Abra https://$DOMAIN y cree la cuenta de administración. Revise el estado con:  docker compose exec backend server ctl doctor"
