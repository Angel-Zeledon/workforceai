# Seguridad, identidad y operación

## Endurecimiento (estilo CIS)

**Clúster / host**
- Pod Security «restricted» en el espacio de nombres (`pod-security.kubernetes.io/enforce=restricted`); el chart ya cumple: no root,
  `readOnlyRootFilesystem`, `drop ALL`, `seccomp RuntimeDefault`, sin montar el token de la cuenta de servicio.
- NetworkPolicies de «todo denegado» activas (`networkPolicy.enabled=true`); limite la salida del runtime a los CIDR de sus modelos.
- Secretos en un gestor (Vault/External Secrets), cifrado en reposo de etcd, RBAC mínimo, imágenes desde su registro con firma verificada.
- TLS 1.2+ con certificados de su CA; HSTS ya se envía.
- Host (Compose): Docker rootless o usuario dedicado, firewall que solo abra 443, `ufw`/`nftables` con salida denegada salvo modelos,
  discos cifrados, NTP, actualizaciones del sistema, auditoría de `docker.sock`.

**Aplicación**
- `AUTH_ENABLED=true`, `TRIAL_ENABLED=false`, `ENABLE_DEMO_RESET=false` (el chart y el bundle ya lo fijan).
- `TRUSTED_PROXIES` con el CIDR de su proxy para leer la IP real; `ALLOWED_ORIGINS` solo su dirección.
- MFA obligatoria en Ajustes › Seguridad; claves de API con permisos mínimos y caducidad.
- **Sandbox de código**: apagado por defecto. Necesita un demonio Docker (privilegiado en K8s con dind): actívelo solo en un nodo y
  espacio de nombres aislados y con política aprobada por seguridad.

## Inicio de sesión único y aprovisionamiento (SSO/SCIM)

Ajustes › Identidad: dominios, **SAML 2.0 / OIDC** (Entra ID, Okta, Keycloak, ADFS…) y **SCIM v2** en
`https://<dominio>/api/v1/scim/v2` con un token portador que genera la pantalla (permiso de la función de TI). Pasos con su IdP:
1. cree la aplicación empresarial con la URL de respuesta que muestra la pantalla, 2. asigne grupos, 3. active el aprovisionamiento
SCIM con el token, 4. mapee grupos a departamentos (el árbol de departamentos y subdepartamentos se refleja). Los accesos y bajas
llegan por SCIM.

## Observabilidad

* Registros en **JSON** por la salida estándar (recójalos con su pila: Loki/ELK/Splunk).
* **Prometheus**: `GET /api/public/v1/metrics` (token de API con permiso `usage:read`). Con el operador:
  `metrics.serviceMonitor.enabled=true` y `metrics.serviceMonitor.tokenSecret=<Secret con la clave token>`.
* **Grafana**: `metrics.grafanaDashboard.enabled=true` crea el ConfigMap del tablero (`files/grafana-dashboard.json`).
  `metrics.prometheusRule.enabled=true` añade la alerta de backend caído.
* SIEM: Ajustes › SIEM (cadena de auditoría firmada).
* `/healthz` para sondas; `server ctl doctor` (base de datos, migraciones, objetos, runtime, modelos, TLS, relojes, disco, licencia).

## Paquete de soporte

`server ctl support-bundle -out soporte.tar.gz` reúne versión, configuración y registros recientes **redactados**: sin secretos
(claves, tokens, contraseñas de URL), sin correos ni IP, y descarta las líneas que llevan texto de usuarios. Revíselo antes de
enviarlo: es un archivo que usted entrega, no se envía solo.
