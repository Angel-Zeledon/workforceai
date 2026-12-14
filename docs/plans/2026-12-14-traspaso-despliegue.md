# Traspaso: desplegar lo de la sesión del 13–14 de diciembre de 2026

Todo está en `main`. Desde la otra máquina: `git pull`, y luego estos pasos.

## 0. Lo último (marca mymlflow, dominios y lo añadido después del primer traspaso)

**Historia reescrita (2026-12-14):** se quitó de la historia de `main` un ejecutable compilado de 73 MB (`backend/server`)
y se hizo push forzado. Si esta copia ya tenía `main` antes, en lugar de `git pull`:
`git fetch origin && git reset --hard origin/main`.

**Migraciones nuevas desde el primer traspaso:** 1630 (reglas de herramientas MCP), 1631 (confirmaciones MCP) y
1640 (ajustes de voz). Corren solas con `deploy.sh`. Los almacenes Snowflake/BigQuery/Databricks no traen migración.

**Dominios (antes de `deploy.sh`):**
1. DNS: `office.mymlflow.com` (esta app), `labs.mymlflow.com` (Laboratorio, repo mlflow), `app.mymlflow.com` (portal,
   repo mlflow) y `learning.mymlflow.com` apuntando a sus servidores. `workforceai.es`, `www.workforceai.es` y
   `app.workforceai.es` se quedan apuntando a este VPS: Caddy los redirige (308) a mymlflow.com/es/office y a
   office.mymlflow.com.
2. `deploy/vps/activate-caddy.sh` exige que el DNS de office.mymlflow.com ya resuelva.
3. Variables del frontend (si no se dan, usan estos valores): `NEXT_PUBLIC_SITE_URL=https://mymlflow.com`,
   `NEXT_PUBLIC_LEARNING_URL=https://learning.mymlflow.com`, `NEXT_PUBLIC_APP_PORTAL_URL=https://app.mymlflow.com`.
   En on-premise, `NEXT_PUBLIC_LANDING_URL=` (vacío) apaga todos los enlaces a nuestros sitios.
4. `UI_BASE_URL` y `ALLOWED_ORIGINS` del backend con `https://office.mymlflow.com`.
5. Correo: sigue saliendo de `no-reply@workforceai.es` con el nombre «mymlflow Office» (decisión del dueño: se deja
   así por ahora).

**Laboratorio, portal, landing y learning (carpeta `mlflow/` de este repo):** su código ya no está en un repo aparte.
En el servidor se clona este repo y se despliega desde `mlflow/` siguiendo `mlflow/infra/README.md` y
`mlflow/handoff/NEXT-SESSION.md` (§Deploy): `cd mlflow/infra/docker` y `docker compose -f docker-compose.prod.yml`
con su `.env`. Los dominios: labs. (apps/web + API), app. (portal, que redirige 308 a labs. las rutas viejas),
mymlflow.com (site) y learning. (learn). El repo `Angel-Zeledon/mlflow` ya no se usa.

**Laboratorio, decisiones ya tomadas:**
- Pasa de app. a labs. y app.mymlflow.com queda para el portal, que redirige 308 a labs. cualquier ruta vieja
  (`/go/*`, `/login`, `/api/*`…).
- **Passkeys:** en el `.env` del servidor alojado poner `PYCARET_WEBAUTHN_RP_ID=mymlflow.com` y
  `PYCARET_WEBAUTHN_ORIGINS=https://labs.mymlflow.com`. Las passkeys creadas en app. dejan de valer una vez (se
  vuelven a crear tras entrar con contraseña); las nuevas sobreviven a futuros cambios de subdominio. No se pone en
  `.env.example` porque ese archivo lo copian los clientes on-premise, que usan su dominio.
- Volver a registrar con labs. las direcciones de vuelta de SAML/Google OAuth y las URL de webhooks de pago.

## 1. Qué entra

Olas A–D completas, la segunda tanda de las auditorías, los 17 huecos de la especificación de seguridad, la interfaz por
perfil (chat, «Mi departamento», «Empresa»), 13 departamentos con sus paquetes, kits de habilidades y catálogo de
conexiones, ayudas «(?)», canales (Teams, complementos de Office, Slack, Gmail, API pública con SDK), constructor de
agentes con importador, pruebas de seguridad automáticas, edición on-premise (licencia firmada, Helm, paquete sin
conexión) y la landing al día. El mapa de qué es real y qué solo está probado con simuladores:
`docs/estado-del-producto-2026-12.md`.

Migraciones nuevas: de la **1200 a la 1621** (todas con su archivo `down`). Se aplican solas al arrancar el backend.

## 2. Desplegar en el VPS (demo)

```bash
cd /opt/workforceai/src && git pull
deploy/vps/backup.sh          # respaldo SIEMPRE antes
deploy/vps/deploy.sh
```

Después, probar con una cuenta de prueba (`/auth/trial` o `https://office.mymlflow.com/prueba`), nunca con datos reales.
Recorrido mínimo: chat, «Mi departamento» (todas las pestañas), «Empresa», Ajustes, `/catalogo`, `/crear-agente`,
`/campo`, `/desarrolladores`, `/estado`.

Para repetir la prueba en navegador en local (Docker): `scripts/dev/e2e/stack.sh up` y `scripts/dev/e2e/tour.sh`
(capturas en `scripts/dev/e2e/out/`). La app queda en `http://localhost:58080`.

## 3. Variables de entorno nuevas (todas opcionales: sin ellas, la función queda apagada o en simulación)

| Variable | Para qué |
|---|---|
| `DEPLOYMENT_MODE` | `hosted` (nuestro VPS, demo) u `onprem` (instalación del cliente: exige licencia) |
| `LICENSE_FILE`, `INSTALL_ID` | archivo de licencia firmado y su identificador de instalación (on-prem) |
| `OFFLINE_MODE` | prohíbe cualquier salida fuera de la red privada (instalación sin internet) |
| `LOCAL_ENDPOINT_HOSTS`, `LOCAL_ENDPOINT_DOMAINS`, `ON_PREM_REGION`, `VLLM_BASE_URL` | modelos locales (vLLM, Ollama…) y su región declarada |
| `EMBEDDINGS_PROVIDER`, `EMBEDDINGS_BASE_URL`, `EMBEDDINGS_MODEL`, `EMBEDDINGS_API_KEY` | búsqueda con embeddings, también locales |
| `PROVIDER_DAILY_USD_CAP_<ID>` | tope diario por proveedor de modelo |
| `PROMPT_CACHE`, `SEMANTIC_CACHE`, `LLM_ZERO_RETENTION` (runtime) | caché de instrucciones, caché semántica (apagada por defecto), retención cero |
| `CONNECTIONS_KEK` | **recomendado**: cifra credenciales y activa la identidad firmada de los agentes |
| `VAULT_ADDR`, `VAULT_TOKEN`/`VAULT_TOKEN_FILE`, `VAULT_NAMESPACE`, `GCP_KMS_SERVICE_ACCOUNT_*` | llaves en Vault / KMS del cliente |
| `SIEM_STREAM` | envío de la auditoría al SIEM |
| `EVIDENCE_SIGNING_KEY`, `EVIDENCE_HOST_LABEL`, `EVIDENCE_INPUTS_DIR` | exportación firmada de evidencias para el auditor (SOC 2/ISO) |
| `M365`, `M365_BOT_APP_ID`, `M365_BOT_APP_SECRET`, `M365_ADDIN_CLIENT_ID`, `M365_CARD_KEY` | Teams y complementos de Office (`docs/runbooks/microsoft-365.md`) |
| `SLACK_CHANNEL`, `GMAIL_ADDON` | Slack y Gmail (`docs/runbooks/slack-y-gmail.md`) |
| `PUBLIC_API_URL` | URL pública de la API para el SDK y los webhooks |
| `CHANNEL_INBOUND_DOMAIN`, `CHANNEL_SIGNING_KEY` | correo entrante por departamento y widget de intranet |
| `WORKFORCE_INSTANCE_ID`, `WORKFORCE_JOB_LEASE_SECONDS` | cola compartida entre varias instancias del backend |
| `TENANT_JANITOR` | limpieza de ramas borradas pasados 30 días |
| `NOTIFY_PUBLIC_URL`, `DRIVE_SPOOL_DIR` | enlaces en avisos y carpeta temporal de subidas |

Slack y Gmail quedan disponibles por defecto (decisión del 13-12); `VENDOR_INTEGRATIONS=off` los apaga.

## 4. Instalación on-premise (cliente)

`docs/onprem/` (requisitos, instalación con Helm o un servidor, sin conexión, modelos, licencia, respaldo,
actualización, seguridad). Emitir una licencia: `server ctl license-keygen` (una sola vez, la clave privada fuera del
producto) y `server ctl license-issue`. Diagnóstico: `server ctl doctor`.

No probado todavía contra un clúster o servidor real: Helm, Compose on-prem, paquete sin conexión con imágenes reales y
la restauración a un minuto concreto (PITR). Mover una empresa entre la demo y una instalación no está construido.

## 5. Lo que te toca a ti (fuera del código)

- **Decisiones:** modelo de licencia (perpetua con mantenimiento o anual; por departamentos o por personas), ediciones,
  custodia de la clave privada de licencias y de la de firmar paquetes, si se ofrece el sandbox on-prem.
- **Microsoft 365, Slack, Google:** registrar las apps y dar el consentimiento de administrador (runbooks citados).
- **Certificación:** generar `EVIDENCE_SIGNING_KEY`, aprobar las políticas borrador, fijar el SLA, contratar auditor
  SOC 2/ISO y prueba de penetración (`docs/compliance/`).
- **Centro de confianza:** proveedor y región del servidor, contacto de seguridad.
- **Asesor legal:** revisar lo marcado «revisa con tu asesor» (SAT/AEAT, PROFECO, PLD, NOM-035, REPSE, festivos).

## 6. Verificación hecha antes del push

Suite completa en una copia congelada de `main` (Go `vet` + `test`, Postgres con `TEST_DATABASE_URL`, runtime `pytest`,
frontend `test:unit`, `check:i18n`, `tsc`, `eslint`), landing (`check.mjs`: «All good») y recorrido en Chromium de
27 pantallas de una empresa de prueba sin errores. Integraciones externas (Teams, Slack, Gmail, KMS, SIEM, ERP/CRM/ITSM,
SSO de un cliente) solo con simuladores.
