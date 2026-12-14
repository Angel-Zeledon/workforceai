# Matriz de controles — SOC 2, ISO 27001:2022 e ISO 42001

**BORRADOR de preparación. Ninguna certificación existe hoy.** Estado: **Cubierto** (el control existe y hay evidencia), **Parcial** (existe la parte técnica, falta proceso o evidencia en el tiempo), **Brecha** (no existe). «Cubierto» significa que la capacidad existe en el producto o la operación, no que un auditor la haya validado. Los números de gaps (G-xx) remiten a `gaps.md`.

Convenciones de evidencia: rutas relativas a la raíz del repositorio. `ctl evidence-export` = `server ctl evidence-export` (`backend/internal/evidence`), **en construcción en esta rama**.

Evidencia técnica transversal citada abajo:

- **Aislamiento (RLS):** Postgres con `FORCE ROW LEVEL SECURITY`, rol `app_user` sin `BYPASSRLS` (migraciones en `backend/migrations/`, p. ej. `down/202_rls_policies_down.sql` revierte las políticas); pruebas `backend/cmd/server/isolation_test.go`, `backend/cmd/server/memory_offices_test.go`.
- **Auditoría encadenada:** `backend/internal/audit/chain.go` (hash encadenado, `Verify`, anclaje externo), pruebas `backend/internal/audit/audit_test.go`; CLI `server ctl audit-verify` (`backend/cmd/server/ctl.go`); exportación JSONL `backend/internal/api/audit.go`, `backend/internal/governance/auditexport.go`.
- **Identidad:** `backend/internal/auth` (Argon2id `password.go`, TOTP `mfa.go`, límites `ratelimit.go`), `backend/internal/sso` (OIDC), `backend/internal/scim`.
- **Cambios:** git + `.github/workflows/ci.yml` (build, vet, test, `-race`, `govulncheck` y `npm audit` no bloqueantes, hadolint, smoke, Playwright), publicación a GHCR con tag `sha-<corto>`; despliegue `deploy/vps/deploy.sh`, respaldo previo en `deploy/vps/backup.sh`, rollback en `docs/DEPLOY.md`.

## 1. SOC 2 — Criterios de servicios de confianza (2017, enfoque 2022)

### CC1 Entorno de control

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC1.1 Integridad y valores éticos | Código de conducta formal inexistente; reglas de uso de agentes y reglas de la casa sí | `backend/internal/houserules`; `policies/uso-aceptable.md` (borrador) | Parcial (G-04) |
| CC1.2 Supervisión del consejo | Sin comité ni consejo que supervise seguridad | — | Brecha (G-11) |
| CC1.3 Estructura, autoridad y responsabilidades | Roles y funciones de plataforma (TI), cumplimiento, finanzas y negocio asignables a personas; organigrama del producto | `backend/internal/auth/functions.go`, `backend/internal/roles`; `docs/architecture/organization.md` | Parcial: el producto lo soporta, falta el organigrama de seguridad propio (G-11) |
| CC1.4 Compromiso con la competencia | Capacitación del producto para clientes (academia); formación interna de seguridad no existe | `backend/internal/academy` | Brecha (G-07) |
| CC1.5 Rendición de cuentas | Acciones atribuidas en la auditoría; sin proceso disciplinario formal | `backend/internal/audit` | Parcial |

### CC2 Información y comunicación

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC2.1 Información de calidad | Registros estructurados, auditoría de pensamiento enmascarada, métricas del producto | `docs/architecture/evidence-chain.md`, `backend/cmd/server/observability.go` | Cubierto |
| CC2.2 Comunicación interna | Sin política comunicada a empleados (borradores sin aprobar) | `docs/compliance/policies/` | Brecha (G-03) |
| CC2.3 Comunicación externa | Centro de confianza público, subprocesadores, divulgación de vulnerabilidades, `security.txt`; página `/estado` y `/confianza/estado-de-cumplimiento` en construcción en esta rama | `mymlflow.com/docs/office/trust/*` (repo mlflow, `apps/site`); `security.txt` por publicar en office.mymlflow.com | Parcial |

### CC3 Evaluación de riesgos

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC3.1–CC3.2 Objetivos y análisis de riesgos | Modelo de amenazas de agentes documentado; **sin registro formal de riesgos** | `docs/architecture/07-seguridad-costos.md`, `docs/architecture/shield.md` | Brecha (G-01) |
| CC3.3 Riesgo de fraude | Separación de funciones en finanzas, topes y aprobaciones | `backend/internal/policy/sod.go`, `backend/internal/policy/spendcap.go`, `backend/internal/api/fincontrols.go` | Parcial |
| CC3.4 Cambios significativos | Sin evaluación de riesgo por cambio mayor documentada | — | Brecha (G-01) |

### CC4 Actividades de monitoreo

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC4.1 Evaluaciones continuas o periódicas | Pruebas automáticas en CI, `govulncheck`, `npm audit`; evaluaciones de calidad de agentes; revisiones de acceso periódicas | `.github/workflows/ci.yml`, `backend/internal/evalcenter`, `backend/internal/accessreview` | Parcial |
| CC4.2 Comunicación de deficiencias | Detección de anomalías y alertas de la oficina; sin proceso de remediación con plazos | `backend/internal/controls/anomaly.go`, `backend/cmd/server/watchdog.go` | Parcial (G-12) |

### CC5 Actividades de control

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC5.1–CC5.2 Selección y desarrollo de controles | Controles deterministas en el backend (permisos, aprobaciones, clases de riesgo de herramientas, tope de gasto) | `backend/internal/policy/engine.go`, `backend/internal/riskallow`, `docs/architecture/06-permisos-autonomia.md` | Cubierto |
| CC5.3 Políticas y procedimientos | Nueve políticas en borrador | `docs/compliance/policies/` | Parcial (G-03) |

### CC6 Controles de acceso lógico y físico

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC6.1 Acceso lógico, protección de activos | RLS, roles `owner/admin/member/viewer`, permisos `recurso:acción` por petición, cifrado de bóveda AES-256-GCM, cifrado con llave propia (BYOK) | `backend/internal/auth`, `backend/internal/byok/byok.go`, `backend/internal/connections` | Cubierto |
| CC6.2 Alta y baja de usuarios | Invitaciones, SCIM 2.0 (alta/baja y revocación de sesiones al instante), autounión por dominio verificado | `backend/internal/scim`, `backend/internal/auth/invitations.go`, `backend/internal/sso/autojoin.go` | Cubierto |
| CC6.3 Roles y mínimo privilegio | Roles estrictos, un admin no se promociona, último owner protegido, funciones separadas (TI, cumplimiento, finanzas), carpetas con acceso por persona | `backend/internal/auth/functions.go`, `backend/internal/api/folder_access.go` | Cubierto |
| CC6.4 Acceso físico | Delegado al proveedor del VPS; sin informe del proveedor recopilado | `docs/DEPLOY.md` | Brecha (G-05) |
| CC6.5 Eliminación de activos | Retención de documentos, borrado según política; sin procedimiento de baja de discos | `backend/internal/docretention`, `backend/internal/api/document_retention.go` | Parcial |
| CC6.6 Protección contra amenazas externas | TLS automático (Caddy), HSTS, límites de tasa, CSRF, `ALLOWED_PROVIDERS`, bloqueo de SSRF en herramientas | `Caddyfile`, `backend/internal/auth/ratelimit.go`, `agent-runtime/app/security.py` | Parcial: sin WAF ni prueba de penetración (G-06) |
| CC6.7 Transmisión y movimiento de datos | TLS, prevención de pérdida de datos (DLP) sobre salidas, retención cero y región por proveedor, enmascarado de identificadores personales | `backend/internal/dlp`, `backend/internal/dataguard`, `agent-runtime/app/pii.py`, `docs/seguridad-datos-y-retencion.md` | Cubierto |
| CC6.8 Software malicioso | Archivos del agente en sandbox; análisis de dependencias en CI | `backend/internal/sandbox`, `backend/cmd/sandbox-runner`, `docs/architecture/code-sandbox.md` | Parcial: sin antivirus de archivos subidos (G-13) |

### CC7 Operaciones del sistema

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC7.1 Detección de vulnerabilidades y cambios de configuración | `govulncheck`, `npm audit` y `hadolint` en CI (no bloqueantes); sin escaneo de infraestructura | `.github/workflows/ci.yml` | Parcial (G-06) |
| CC7.2 Monitoreo de anomalías | Anomalías de agentes con interruptor de parada; auditoría exportable en JSONL para SIEM; **no hay conector de envío (sink) a un SIEM implementado** | `backend/internal/controls/anomaly.go`, `backend/internal/api/audit.go` | Parcial (G-08) |
| CC7.3 Evaluación de eventos | Sin procedimiento de clasificación documentado (borrador en política) | `policies/respuesta-a-incidentes.md` | Brecha (G-02) |
| CC7.4 Respuesta a incidentes | Interruptor de emergencia por empresa (`server ctl freeze/lockdown/release`), parada por departamento | `backend/cmd/server/ctl.go`, `backend/internal/controls/controls.go`, `backend/internal/controls/officestop.go` | Parcial: sin plan probado ni guardia (G-02, G-09) |
| CC7.5 Recuperación | Respaldo nocturno de Postgres y espejo de objetos; restauración no probada | `deploy/vps/backup.sh`, `docs/DEPLOY.md` | Parcial (G-10) |

### CC8 Gestión de cambios

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC8.1 Autorización, prueba y aprobación de cambios | Git, CI con pruebas y `-race`, imágenes por commit, respaldo antes de cada despliegue, rollback documentado. Sin revisión de código obligatoria ni protección de rama verificada | `.github/workflows/ci.yml`, `deploy/vps/deploy.sh`, `docs/DEPLOY.md` | Parcial (G-14) |

### CC9 Mitigación de riesgos

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| CC9.1 Continuidad del negocio | Sin plan de continuidad probado | `policies/continuidad-y-recuperacion.md` (borrador) | Brecha (G-10) |
| CC9.2 Gestión de proveedores | Lista pública de subprocesadores; sin evaluación ni contratos de tratamiento archivados | `mymlflow.com/docs/office/trust/subprocessors` (repo mlflow, `apps/site`) | Parcial (G-05) |

### A1 Disponibilidad

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| A1.1 Capacidad | Un solo VPS; límites de tasa y topes por persona/empresa; sin monitoreo de capacidad formal | `backend/internal/personquota`, `agent-runtime/app/rate_limit.py` | Parcial |
| A1.2 Protecciones ambientales y recuperación | Respaldos 14 días; sin redundancia ni sitio alterno | `deploy/vps/backup.sh` | Parcial (G-10) |
| A1.3 Pruebas de recuperación | No se han probado restauraciones | — | Brecha (G-10) |

### C1 Confidencialidad

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| C1.1 Identificar y proteger información confidencial | Separación por oficina, permisos de carpeta, DLP, enmascarado de identificadores, bóveda y BYOK | `backend/internal/dlp`, `backend/internal/byok`, `agent-runtime/app/pii.py` | Cubierto |
| C1.2 Eliminación de información confidencial | Retención por documento, conservación legal que bloquea borrado, exportación | `backend/internal/docretention`, `backend/internal/legalhold` | Parcial: BYOK no cubre aún blobs de artefactos ni tablas (G-15) |

### PI1 Integridad del procesamiento

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| PI1.1–PI1.5 Calidad, entradas, procesamiento y salidas | Validación de esquemas de herramientas, aprobaciones humanas, cadena de evidencia anti-fabricación, puntaje de calidad, evaluaciones | `backend/internal/jsonvalid`, `docs/architecture/evidence-chain.md`, `backend/internal/quality`, `backend/internal/evalcenter` | Parcial: el criterio PI1 solo aplica si el cliente lo pide |

### P1–P8 Privacidad (si se incluye en el alcance)

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| P1 Aviso | Página pública de protección de datos | `mymlflow.com/docs/office/trust/data-protection` (repo mlflow, `apps/site`) | Parcial |
| P2 Elección y consentimiento | Gestionado por la empresa cliente (responsable del tratamiento) | — | Parcial |
| P3–P4 Recolección y uso | Minimización: el modelo recibe datos enmascarados; modos por departamento | `docs/seguridad-datos-y-retencion.md`, `backend/internal/api/dataguard.go` | Cubierto |
| P5 Acceso | Exportación de datos; sin portal de solicitudes de titulares | `backend/internal/governance` | Parcial (G-16) |
| P6 Divulgación y notificación | Lista de subprocesadores; plazos de notificación por definir | `mymlflow.com/docs/office/trust/subprocessors` (repo mlflow, `apps/site`) | Parcial (G-02) |
| P7 Calidad | Datos corregibles por la propia empresa | — | Parcial |
| P8 Supervisión y cumplimiento | Sin DPO designado ni registro de tratamientos propio | — | Brecha (G-16) |

## 2. ISO/IEC 27001:2022 — Anexo A (agrupado)

Requisitos del SGSI (cláusulas 4–10: alcance, política, evaluación y tratamiento de riesgos, declaración de aplicabilidad, auditoría interna, revisión por la dirección, mejora): **Brecha** (G-01, G-11, G-17). Hoy no existe SGSI formal.

### A.5 Controles organizativos

| Controles | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| 5.1 Políticas de seguridad; 5.2 Roles; 5.3 Separación de funciones; 5.4 Responsabilidades de la dirección | Borradores de política; funciones asignables y separación de funciones en finanzas | `docs/compliance/policies/`, `backend/internal/policy/sod.go`, `backend/internal/auth/functions.go` | Parcial |
| 5.5–5.6 Contacto con autoridades y grupos | Sin lista de contactos | — | Brecha |
| 5.7 Inteligencia de amenazas | Sin proceso | — | Brecha |
| 5.8 Seguridad en proyectos | Seguridad de agentes en el diseño (`docs/architecture/07-seguridad-costos.md`) | | Parcial |
| 5.9–5.11 Inventario, uso aceptable, devolución de activos | Inventario de agentes y conexiones en el producto; sin inventario de activos propios | `backend/internal/agentcatalog`, `backend/internal/connections` | Parcial (G-18) |
| 5.12–5.13 Clasificación y etiquetado | Clasificación por modo de datos personales y carpetas; sin esquema formal | `policies/clasificacion-y-retencion-de-datos.md` | Parcial |
| 5.14 Transferencia de información | TLS, DLP, región por proveedor | `backend/internal/dlp`, `backend/internal/dataguard` | Cubierto |
| 5.15–5.18 Control de acceso, identidad, autenticación, derechos de acceso | RLS, roles, SSO, MFA exigible, SCIM, revisiones de acceso con campañas | `backend/internal/auth`, `backend/internal/accessreview`, `backend/internal/api/access_reviews.go` | Cubierto |
| 5.19–5.23 Proveedores y servicios en la nube | Lista de subprocesadores; sin evaluación; ver G-05 | `mymlflow.com/docs/office/trust/subprocessors` (repo mlflow, `apps/site`) | Parcial |
| 5.24–5.28 Gestión de incidentes | Interruptor de emergencia y auditoría; sin plan probado | `backend/cmd/server/ctl.go`, `backend/internal/audit` | Parcial |
| 5.29–5.30 Continuidad y TIC | Respaldo; sin plan ni pruebas | `deploy/vps/backup.sh` | Parcial |
| 5.31–5.34 Requisitos legales, propiedad intelectual, registros, privacidad | Conservación legal, retención, privacidad por defecto | `backend/internal/legalhold`, `docs/seguridad-datos-y-retencion.md` | Parcial |
| 5.35–5.36 Revisión independiente y cumplimiento de políticas | Ninguna revisión independiente | — | Brecha (G-06, G-17) |
| 5.37 Procedimientos operativos documentados | `docs/DEPLOY.md`, `docs/runbooks/` | | Parcial |

### A.6 Controles de personas

| Controles | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| 6.1 Verificación de antecedentes | No existe | — | Brecha (G-07) |
| 6.2–6.3 Términos de empleo, concienciación y formación | No existe formación interna de seguridad | — | Brecha (G-07) |
| 6.4 Proceso disciplinario | No existe | — | Brecha |
| 6.5 Terminación | Baja de personas en el producto con revocación de sesiones; procedimiento interno no documentado | `backend/internal/scim` | Parcial |
| 6.6 Acuerdos de confidencialidad | Por definir | — | Brecha (G-07) |
| 6.7 Trabajo remoto | Sin política | — | Brecha |
| 6.8 Reporte de eventos | Canal público de divulgación; canal interno sin definir | `mymlflow.com/docs/office/trust/vulnerability-disclosure` (repo mlflow, `apps/site`) | Parcial |

### A.7 Controles físicos

| Controles | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| 7.1–7.14 Perímetro, oficinas, vigilancia, equipos, cableado, mantenimiento, eliminación | Centro de datos del proveedor del VPS (sin informe recopilado); equipos del personal sin política | `docs/DEPLOY.md` | Brecha (G-05, G-19) |

### A.8 Controles tecnológicos

| Controles | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| 8.1 Dispositivos de usuario final | Sin gestión de dispositivos | — | Brecha (G-19) |
| 8.2–8.5 Acceso privilegiado, restricción de información, acceso al código, autenticación segura | Roles, funciones, permisos por carpeta, Argon2id, bloqueo tras 5 intentos, MFA | `backend/internal/auth/password.go`, `backend/internal/auth/mfa.go` | Cubierto |
| 8.6 Gestión de capacidad | Topes, límites de tasa | `backend/internal/personquota` | Parcial |
| 8.7 Protección contra malware | Sandbox de código; sin antivirus de archivos | `backend/internal/sandbox` | Parcial (G-13) |
| 8.8 Gestión de vulnerabilidades técnicas | `govulncheck`, `npm audit` no bloqueantes; sin prueba de penetración | `.github/workflows/ci.yml` | Parcial (G-06) |
| 8.9 Gestión de la configuración | Configuración como código (`docker-compose*.yml`, `deploy/vps`); constraints exactas del runtime | `agent-runtime/constraints.txt`, `deploy/vps/docker-compose.yml` | Cubierto |
| 8.10–8.12 Eliminación, enmascarado y prevención de fuga de datos | Retención, enmascarado de PII, DLP | `backend/internal/docretention`, `agent-runtime/app/pii.py`, `backend/internal/dlp` | Cubierto |
| 8.13 Respaldo | Nocturno, 14 días, con comprobación de tamaño; sin cifrado fuera del servidor ni copia remota verificada | `deploy/vps/backup.sh` | Parcial (G-10) |
| 8.14 Redundancia | Ninguna (servidor único) | — | Brecha (G-10) |
| 8.15–8.17 Registro, monitoreo, sincronización de relojes | Auditoría encadenada, exportable; sin conector a SIEM; sin monitoreo de hosts | `backend/internal/audit/chain.go` | Parcial (G-08) |
| 8.18 Programas de utilidad privilegiados | `server ctl` exige acceso a la base de datos y registra | `backend/cmd/server/ctl.go` | Cubierto |
| 8.19–8.20 Software y redes | Imágenes versionadas; red interna de contenedores; Caddy como único punto público | `docker-compose.prod.yml`, `Caddyfile` | Parcial |
| 8.21–8.22 Seguridad y segregación de redes | Contenedores en red interna; conector de red interna opcional | `connector/` | Parcial |
| 8.23 Filtrado web | Herramienta web con restricciones de destino | `agent-runtime/app/security.py` | Parcial |
| 8.24 Criptografía | AES-256-GCM, Argon2id, JWT RS256/ES256 para SSO, BYOK, TLS automático | `backend/internal/byok`, `backend/internal/connections` | Cubierto |
| 8.25–8.29 Ciclo de desarrollo seguro y pruebas | CI con pruebas, `-race`, análisis de dependencias; sin revisión de seguridad de código formal | `.github/workflows/ci.yml` | Parcial (G-14) |
| 8.30 Desarrollo subcontratado | No aplica hoy [COMPLETAR] | — | Parcial |
| 8.31 Separación de entornos | Entornos local/demo/producción con composición distinta; sin entorno de preproducción | `docker-compose.yml`, `docker-compose.demo.yml`, `docker-compose.prod.yml` | Parcial |
| 8.32 Gestión de cambios | Ver CC8.1 | `.github/workflows/ci.yml`, `deploy/vps/deploy.sh` | Parcial (G-14) |
| 8.33 Información de prueba | Datos de demostración sintéticos | `backend/internal/demodata` | Cubierto |
| 8.34 Protección durante auditorías | Auditoría de solo anexado, cuenta de ejecución de `ctl` | `backend/internal/audit` | Parcial |

## 3. ISO/IEC 42001:2023 — Anexo A (sistema de gestión de IA)

Requisitos del sistema (cláusulas 4–10: contexto, liderazgo, política de IA, evaluación de riesgos e impacto de la IA, auditoría interna, revisión): **Brecha** (G-01, G-11, G-17, G-20).

| Control | Qué hace hoy | Evidencia | Estado |
|---|---|---|---|
| A.2 Políticas de IA (política, alineación, revisión) | Borrador de política de gobierno de IA | `policies/gobierno-de-ia.md` | Parcial (G-03) |
| A.3 Organización interna (roles, reporte de preocupaciones) | Funciones separadas; canal de incidencias de agentes y retroalimentación | `backend/internal/auth/functions.go`, `backend/cmd/server/feedback.go` | Parcial |
| A.4 Recursos para sistemas de IA (datos, herramientas, cómputo, personas) | Catálogo de agentes, conexiones, presupuestos y topes por departamento | `backend/internal/agentcatalog`, `backend/internal/budgetcaps` | Parcial |
| A.5 Evaluación de impacto de los sistemas de IA | No hay evaluación de impacto formal por agente o caso de uso | — | Brecha (G-20) |
| A.6 Ciclo de vida del sistema de IA (diseño, verificación, despliegue, operación, registros) | Evaluaciones y puntaje de calidad, ensayos, escalera de confianza, historial de cambios de agentes, registros | `backend/internal/evalcenter`, `backend/internal/quality`, `backend/internal/agentchange`, `backend/internal/agenthistory`, `docs/architecture/trust-ladder.md`, `docs/architecture/rehearsal.md` | Parcial |
| A.7 Datos para sistemas de IA (calidad, procedencia, preparación) | Cadena de evidencia anti-fabricación, enmascarado de PII, índice de documentos con permisos de la persona | `docs/architecture/evidence-chain.md`, `backend/internal/docindex` | Parcial |
| A.8 Información para las partes interesadas (documentación, comunicación de incidentes, uso previsto) | Centro de confianza, indica qué modelo respondió; sin tarjetas de modelo por agente | `mymlflow.com/docs/office/trust` (repo mlflow, `apps/site`), `docs/architecture/chat-routing.md` | Parcial |
| A.9 Uso de sistemas de IA (procesos de uso responsable, supervisión humana, objetivos) | Aprobaciones humanas, niveles de autonomía, clases de riesgo (LEER/BORRADOR/ESCRIBIR/DESTRUCTIVO), interruptor de parada, abogado del diablo | `backend/internal/riskallow`, `docs/architecture/06-permisos-autonomia.md`, `backend/internal/controls`, `docs/architecture/devils-advocate.md` | Cubierto |
| A.10 Terceros y clientes (proveedores, clientes, asignación de responsabilidades) | Proveedores de modelos con retención cero configurable, región, BYOK; agentes externos registrados y gobernados; sin evaluación de proveedores | `backend/internal/dataguard`, `backend/internal/extagents`, `docs/seguridad-datos-y-retencion.md` | Parcial (G-05) |
