# Instalación sin conexión (air-gapped)

## Paquete firmado

El proveedor genera, en su equipo de lanzamiento (con Internet), un paquete único:

```bash
deploy/airgap/export-bundle.sh 1.0.0 "" /ruta/fuera-del-repo/release-signing.pem ./dist
```

Contiene: imágenes (`docker save`), un **SBOM CycloneDX** por imagen, el chart Helm, el bundle Compose, las guías, `SHA256SUMS` y un
`manifest.json` **firmado con Ed25519** (la clave privada de firma vive fuera del producto). Se entrega también `*.sha256` del tar y la
clave **pública** por un canal aparte.

## Importar en su red

```bash
deploy/airgap/import-bundle.sh stage workforce-1.0.0.airgap.tar vendor-release.pub registry.suempresa.local/workforce
# muestra la versión, el contenido del manifiesto y los SBOM; carga las imágenes y las sube a su registro
deploy/airgap/import-bundle.sh approve 1.0.0      # un administrador escribe APROBAR: recién entonces se activa
```

El paso `stage` **nunca omite** la verificación: sin una firma válida del manifiesto, o si algún archivo no coincide con sus
checksums, no se carga nada (`deploy/airgap/test-verify.sh` lo prueba: firma de otra clave, imagen alterada, manifiesto editado,
checksum falso). La activación es un paso aparte para que usted revise qué cambia (versión actual vs nueva, SBOM) y haga un respaldo.

## Garantías de «cero llamadas»

* `OFFLINE_MODE=true` (`deployment.offline=true`): el backend instala una guardia de salida que **solo** permite conectar con
  direcciones privadas (RFC 1918, loopback, enlace local); el runtime restringe los proveedores a los propios o Azure privado;
  se apagan integraciones de proveedores, prueba y cobros.
* El runtime desactiva por defecto la telemetría de sus dependencias (CrewAI, litellm, OTEL) y no descarga tablas de precios.
* El frontend no usa fuentes ni CDN externos (tipografías incluidas en la imagen).
* **Comprobación «Modo sin conexión»**: en Administración › Licencia lista todo destino configurado fuera de su red (por ejemplo, la
  videollamada por defecto apunta a un Jitsi público: ponga el suyo en `MEETINGS_JITSI_BASE_URL`). También `server ctl doctor`.
* Complemento a nivel de red: en Kubernetes las NetworkPolicies ya niegan la salida a Internet; en Compose use el firewall del host.
