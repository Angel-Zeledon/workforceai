# Evidencia automática para el auditor y página de estado

Estado: implementado en esta rama (código en `backend/internal/evidence`, `backend/internal/status`, `backend/cmd/server/evidence.go`,
`backend/internal/api/evidence_status.go`). Sin certificación: esto solo reúne y firma evidencia.

## Paquete de evidencia

Un zip con `manifest.json` (SHA-256 de cada archivo), `manifest.sig` (firma Ed25519 del manifiesto) y:

| Archivo | Contenido | Controles que apoya |
|---|---|---|
| `audit/chain-verification.json` | Resultado de verificar la cadena de hashes de la auditoría | CC4.1, CC7.2; A.8.15 |
| `audit/access-and-role-changes.jsonl` | Cambios de miembros, funciones, invitaciones, SSO, SCIM, políticas de acceso, revisiones de acceso | CC6.1-CC6.3; A.5.15-A.5.18 |
| `audit/retention-legal-hold-and-keys.jsonl` | Conservación legal, retención, llave propia, modo de datos personales | C1.2; A.5.33, A.8.10 |
| `audit/evidence-and-audit-exports.jsonl` | Extracciones de auditoría y de evidencia | CC4.1 |
| `audit/emergency-controls.jsonl` | Interruptor de emergencia y denegaciones | CC7.3-CC7.5 |
| `access-reviews/campaigns.json` | Campañas de revisión de accesos con cada línea y su decisión | CC6.2-CC6.3; A.5.18 |
| `identity/members-and-roles.json` | Personas, rol, funciones, MFA activo | CC6.1-CC6.3; A.5.17, A.8.5 |
| `identity/sign-in-policy.json` | MFA exigido, SSO exigido, SSO configurado | CC6.1, CC6.6; A.8.5 |
| `change-management/changes.json` | Commits y etiquetas del periodo (origen: servidor anfitrión) | CC8.1; A.8.32 |
| `host/backup-log.txt`, `host/backup-files.txt` | Bitácora de respaldos y respaldos existentes (origen: servidor anfitrión) | A1.2-A1.3; A.8.13 |
| `operations/siem-sink-status.json` | Declara que NO hay envío continuo a un SIEM; la extracción es bajo demanda | CC7.2 |

Lo que no se pudo recoger figura en `unavailable` del manifiesto con el motivo; nunca se omite en silencio ni se inventa.
Los archivos con `origin: host` los entrega el operador del servidor y la aplicación los incluye tal como llegan.

## Cómo se usa

1. Una vez: `docker compose exec wf-backend server ctl evidence-keygen`. La línea `EVIDENCE_SIGNING_KEY=...` va solo a `deploy/vps/.env`;
   la huella se entrega al auditor por otro canal. Sin la variable la exportación está apagada.
2. En el servidor, antes de exportar: `deploy/vps/evidence-inputs.sh` (deja bitácora de respaldos e historial de git en `/opt/workforceai/evidence-inputs`,
   montado de solo lectura en el contenedor).
3. Exportar: `server ctl evidence-export -org ORG -period 2026-01-01..2026-06-30 -out evidencia.zip`, o desde la aplicación
   `POST /api/v1/compliance/evidence-export {from,to}` (solo administración de la plataforma o cumplimiento; máximo 400 días).
4. Verificar: `server ctl evidence-verify -file evidencia.zip -fingerprint HUELLA`.

Cada exportación deja `evidence.export_started` y `evidence.exported` en la auditoría encadenada.

Límites: el paquete es de una empresa (la del contexto), no de toda la plataforma; solo cubre lo que la plataforma sabe (no el
acceso al VPS, a GitHub ni a los demás sistemas del operador, que son brecha G-xx de `gaps.md`); el historial de git sale de la
rama desplegada, no prueba que haya habido revisión de código.

## Página de estado

`https://office.mymlflow.com/estado` lee `GET /api/v1/status` (pública, caché de 30 s): aplicación, API, motor de agentes y base de datos,
como «funciona / degradado / interrumpido», más incidentes. No muestra textos de error, versiones ni datos de empresas.
Los incidentes los publica el operador (son de toda la plataforma, no de una empresa):

    server ctl incident-open -title "Lentitud en el API" -body "Investigamos." -impact major -components api
    server ctl incident-update -id inc_... -state resolved -body "Resuelto."
    server ctl incident-list

Migración `1440_status_incidents.sql` (tabla global sin datos de empresas). El compromiso de disponibilidad es el borrador de `sla.md`.
