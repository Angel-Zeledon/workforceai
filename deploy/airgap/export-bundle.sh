#!/usr/bin/env bash
# LADO DEL PROVEEDOR (equipo de lanzamiento, con Internet): arma el paquete de instalación sin conexión.
#   export-bundle.sh <version> <registro-origen|""> <clave-privada-ed25519.pem> [salida]
# Resultado: workforce-<version>.airgap.tar con images/*.tar (docker save), SBOM CycloneDX por imagen, chart Helm, compose on-prem,
# docs, SHA256SUMS y manifest.json FIRMADO (Ed25519). La clave privada de firma vive FUERA del producto y del repositorio.
set -euo pipefail
VER="${1:?versión}"; REG="${2-}"; KEY="${3:?clave privada Ed25519 (PEM)}"; OUTDIR="${4:-./dist}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d)"; PKG="$WORK/workforce-$VER"; mkdir -p "$PKG/images" "$PKG/sbom" "$OUTDIR"
IMAGES=("${REG}aiworkforce-backend:$VER" "${REG}aiworkforce-frontend:$VER" "${REG}aiworkforce-agent-runtime:$VER" "${REG}aiworkforce-sandbox-runner:$VER"
        "postgres:16.6-alpine" "redis:7.4.2-alpine" "rustfs/rustfs:1.0.1" "caddy:2.8-alpine" "minio/mc:RELEASE.2024-10-02T08-27-28Z")
echo "== Imágenes"
for img in "${IMAGES[@]}"; do
  docker image inspect "$img" >/dev/null 2>&1 || docker pull "$img"
  f="$(echo "$img" | tr '/:' '__').tar"; docker save "$img" -o "$PKG/images/$f"
  if command -v syft >/dev/null; then syft "$img" -o cyclonedx-json > "$PKG/sbom/${f%.tar}.cdx.json"
  else docker run --rm -v /var/run/docker.sock:/var/run/docker.sock anchore/syft:v1.14.0 "$img" -o cyclonedx-json > "$PKG/sbom/${f%.tar}.cdx.json" || echo "AVISO: sin SBOM para $img"; fi
done
echo "== Chart, compose y documentos"
cp -R "$ROOT/deploy/helm/workforce" "$PKG/helm"; cp -R "$ROOT/deploy/onprem" "$PKG/onprem"; cp -R "$ROOT/deploy/airgap" "$PKG/airgap"; cp -R "$ROOT/docs/onprem" "$PKG/docs"
rm -f "$PKG/onprem/.env"
echo "== Checksums y manifiesto firmado"
( cd "$PKG" && find . -type f ! -name SHA256SUMS ! -name manifest.json ! -name manifest.sig -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS )
IMGJSON="$(printf '"%s",' "${IMAGES[@]}" | sed 's/,$//')"
printf '{"format":"wfai-airgap-v1","version":"%s","created":"%s","images":[%s],"sha256sums":"%s"}\n' "$VER" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$IMGJSON" "$(sha256sum "$PKG/SHA256SUMS" | cut -d' ' -f1)" > "$PKG/manifest.json"
openssl pkeyutl -sign -inkey "$KEY" -rawin -in "$PKG/manifest.json" -out "$PKG/manifest.sig"
tar -C "$WORK" -cf "$OUTDIR/workforce-$VER.airgap.tar" "workforce-$VER"
( cd "$OUTDIR" && sha256sum "workforce-$VER.airgap.tar" > "workforce-$VER.airgap.tar.sha256" )
echo "Listo: $OUTDIR/workforce-$VER.airgap.tar  (+ .sha256). Entregue también la clave PÚBLICA de firma por un canal aparte."
