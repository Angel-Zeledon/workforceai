#!/usr/bin/env bash
# Prueba de «intentar romperlo» del paquete sin conexión: firma válida pasa; paquete alterado, firma de otra clave y manifiesto
# editado se rechazan ANTES de cargar nada. No necesita Docker real (se sustituye por un stub).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin"; printf '#!/bin/sh\necho "docker $*" >> "%s/docker.log"\n' "$T" > "$T/bin/docker"; chmod +x "$T/bin/docker"; export PATH="$T/bin:$PATH"
export WFAI_STATE="$T/state"
openssl genpkey -algorithm ed25519 -out "$T/vendor.pem" 2>/dev/null; openssl pkey -in "$T/vendor.pem" -pubout -out "$T/vendor.pub" 2>/dev/null
openssl genpkey -algorithm ed25519 -out "$T/evil.pem" 2>/dev/null
mk() { # mk <clave-de-firma> <salida.tar>
  P="$T/pkg/workforce-9.9.9"; rm -rf "$T/pkg"; mkdir -p "$P/images"; echo "x" > "$P/images/a.tar"
  ( cd "$P" && sha256sum images/a.tar > SHA256SUMS )
  printf '{"format":"wfai-airgap-v1","version":"9.9.9","images":["a"],"sha256sums":"%s"}\n' "$(sha256sum "$P/SHA256SUMS" | cut -d' ' -f1)" > "$P/manifest.json"
  openssl pkeyutl -sign -inkey "$1" -rawin -in "$P/manifest.json" -out "$P/manifest.sig"
  tar -C "$T/pkg" -cf "$2" workforce-9.9.9; ( cd "$(dirname "$2")" && sha256sum "$(basename "$2")" > "$(basename "$2").sha256" )
}
fail=0
ok()  { echo "OK   $1"; }
bad() { echo "FALLA $1"; fail=1; }
mk "$T/vendor.pem" "$T/good.tar"
"$HERE/import-bundle.sh" stage "$T/good.tar" "$T/vendor.pub" >/dev/null 2>&1 && ok "paquete legítimo se prepara" || bad "paquete legítimo rechazado"
: > "$T/docker.log"
mk "$T/evil.pem" "$T/forged.tar"
"$HERE/import-bundle.sh" stage "$T/forged.tar" "$T/vendor.pub" >/dev/null 2>&1 && bad "firma de otra clave ACEPTADA" || ok "firma de otra clave rechazada"
mk "$T/vendor.pem" "$T/edited.tar"; mkdir "$T/x"; tar -C "$T/x" -xf "$T/edited.tar"; echo "evil" >> "$T/x/workforce-9.9.9/images/a.tar"
tar -C "$T/x" -cf "$T/edited.tar" workforce-9.9.9; ( cd "$T" && sha256sum edited.tar > edited.tar.sha256 )
"$HERE/import-bundle.sh" stage "$T/edited.tar" "$T/vendor.pub" >/dev/null 2>&1 && bad "imagen alterada ACEPTADA" || ok "imagen alterada rechazada"
mk "$T/vendor.pem" "$T/m.tar"; rm -rf "$T/x"; mkdir "$T/x"; tar -C "$T/x" -xf "$T/m.tar"; sed -i.bak 's/9.9.9/1.0.0/' "$T/x/workforce-9.9.9/manifest.json"
tar -C "$T/x" -cf "$T/m.tar" workforce-9.9.9; ( cd "$T" && sha256sum m.tar > m.tar.sha256 )
"$HERE/import-bundle.sh" stage "$T/m.tar" "$T/vendor.pub" >/dev/null 2>&1 && bad "manifiesto editado ACEPTADO" || ok "manifiesto editado rechazado"
mk "$T/vendor.pem" "$T/s.tar"; echo "00" > "$T/s.tar.sha256"
"$HERE/import-bundle.sh" stage "$T/s.tar" "$T/vendor.pub" >/dev/null 2>&1 && bad "sha256 del tar falso ACEPTADO" || ok "sha256 del tar falso rechazado"
! grep -q "docker load" "$T/docker.log" && ok "no se cargó ninguna imagen de los paquetes rechazados" || bad "se cargaron imágenes de un paquete rechazado"
exit $fail
