#!/usr/bin/env bash
# LADO DEL CLIENTE (sin Internet). Dos pasos separados: el paquete NO se activa solo.
#   import-bundle.sh stage    <paquete.tar> <clave-publica.pem> [registro-destino]   verifica firma y checksums, carga imágenes y lista los cambios
#   import-bundle.sh approve  <versión>                                               un administrador aprueba y activa la versión (compose o helm)
# La verificación NUNCA se omite: sin firma válida no se carga nada.
set -euo pipefail
STATE="${WFAI_STATE:-/var/lib/wfai-airgap}"; mkdir -p "$STATE"
cmd="${1:-}"
case "$cmd" in
stage)
  TAR="${2:?paquete}"; PUB="${3:?clave pública}"; DEST="${4-}"
  [ -f "$TAR.sha256" ] && ( cd "$(dirname "$TAR")" && sha256sum -c "$(basename "$TAR").sha256" ) || { echo "Falta o falla el .sha256 del paquete."; exit 1; }
  W="$STATE/staging"; rm -rf "$W"; mkdir -p "$W"; tar -C "$W" -xf "$TAR"; P="$(echo "$W"/workforce-*)"
  openssl pkeyutl -verify -pubin -inkey "$PUB" -rawin -in "$P/manifest.json" -sigfile "$P/manifest.sig" >/dev/null || { echo "FIRMA INVÁLIDA: el paquete fue alterado o no es del proveedor. No se carga nada."; rm -rf "$W"; exit 1; }
  want="$(sed -n 's/.*"sha256sums":"\([0-9a-f]*\)".*/\1/p' "$P/manifest.json")"; have="$(sha256sum "$P/SHA256SUMS" | cut -d' ' -f1)"
  [ "$want" = "$have" ] || { echo "SHA256SUMS no coincide con el manifiesto firmado."; exit 1; }
  ( cd "$P" && sha256sum -c SHA256SUMS --quiet ) || { echo "Algún archivo del paquete no coincide con sus checksums."; exit 1; }
  VER="$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$P/manifest.json")"
  CUR="$(cat "$STATE/active-version" 2>/dev/null || echo 'ninguna')"
  echo "== Cambios que traería la versión $VER (activa hoy: $CUR)"; sed 's/,/\n  /g; s/[][{}]//g' "$P/manifest.json"
  for f in "$P"/sbom/*.cdx.json; do [ -f "$f" ] && echo "SBOM: $(basename "$f") ($(grep -o '"name"' "$f" | wc -l | tr -d ' ') componentes)"; done
  for t in "$P"/images/*.tar; do
    docker load -i "$t" | sed 's/^Loaded image: //' | while read -r img; do
      [ -n "$DEST" ] && case "$img" in aiworkforce-*) docker tag "$img" "$DEST/$img" && docker push "$DEST/$img";; esac
    done
  done
  echo "$VER" > "$STATE/staged-version"; mv "$P" "$STATE/bundle-$VER"
  echo "Imágenes cargadas. Falta la APROBACIÓN: import-bundle.sh approve $VER" ;;
approve)
  VER="${2:?versión}"; [ "$(cat "$STATE/staged-version" 2>/dev/null)" = "$VER" ] || { echo "La versión $VER no está en preparación."; exit 1; }
  read -r -p "Aprobar la activación de $VER (haga un respaldo antes). Escriba APROBAR: " a; [ "$a" = "APROBAR" ] || exit 1
  B="$STATE/bundle-$VER"
  if [ -n "${KUBECONFIG:-}" ] && command -v helm >/dev/null; then helm upgrade --install workforce "$B/helm" --reuse-values --set global.imageTag="$VER" --atomic --timeout 15m
  else ( cd "$B/onprem" && cp -n ../../../../.env . 2>/dev/null || true; IMAGE_TAG="$VER" docker compose up -d ); fi
  echo "$VER" > "$STATE/active-version"; echo "Activada $VER. Plan de vuelta atrás: docs/onprem/actualizacion.md" ;;
*) sed -n 2,6p "$0"; exit 2 ;;
esac
