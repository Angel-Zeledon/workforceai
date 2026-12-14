# Estado del producto (diciembre de 2026): qué módulo es qué, dónde está y qué tan real es

Mapa para el dueño: qué hay en `main`, dónde vive en el código y qué se ha comprobado de verdad. Se escribió leyendo el código y los mensajes de fusión de `main` el 13 de diciembre de 2026; es una foto, no una promesa. Para lo que dicen el sitio y la documentación pública, mira `landing/` (el sitio se mantiene a la par de este documento).

## Cómo leer los estados

| Estado | Significa |
|---|---|
| **Hecho** | Funciona con lógica propia y tiene pruebas automáticas. No depende de un servicio de un tercero para decir que funciona. |
| **Parcial** | Funciona en parte, o falta una pieza que el módulo necesita para ser completo. |
| **Solo simulado** | El código existe y las pruebas pasan, pero **solo contra servidores o clientes falsos**. Nunca se ha probado contra el servicio real (Microsoft, Google, Slack, SAP, un proveedor de identidad, una nube con KMS…). Hasta que alguien lo pruebe con una cuenta real, se trata como no verificado. |
| **Falta** | No existe en `main`. |

Dos avisos que valen para todo:

- Los tests de Postgres solo corren con `TEST_DATABASE_URL`; sin él se saltan y la suite parece verde (ver `CLAUDE.md`). La seguridad por filas (RLS) y las migraciones se comprueban así.
- «Hecho» no quiere decir «validado con clientes». Ningún módulo se ha validado con una empresa grande o regulada.

## Negocio y despliegue

| Módulo | Dónde está | Estado |
|---|---|---|
| Modelo de negocio: licencia, no suscripción | `CLAUDE.md`, `docs/competitive-review-2026-12-onprem-y-siguientes.md`, `landing/` | Decidido y reflejado en el sitio. |
| Edición on-premise: instalador, actualización sin conexión, licencia firmada, alta disponibilidad, copias PITR | En construcción; no está en `main` | **Falta** («en preparación» en el sitio). Hoy se despliega con Docker Compose en un nodo (`docker-compose.prod.yml`, `deploy/vps/`, `docs/DEPLOY.md`). |
| Gestión de la licencia (archivo firmado que funcione sin conexión) | No está en `main` | **Falta**. |
| Cobros del sitio alojado (demo) | `backend/internal/billing`, `docs/architecture/billing-onvo.md` | Hecho en modo de prueba; es de la demo, no del producto on-premise. |
| Modelo local (vLLM, Ollama) | `agent-runtime/app/providers.py` (`custom`) | **Parcial**: el camino existe y se prueba sin red; no se ha medido con un modelo real ni hay guía de GPU. |
| Azure OpenAI | Mismo camino `custom` | **Solo simulado**: ni se ha probado contra Azure. |
| Certificaciones (SOC 2, ISO 27001, ISO 42001) | `docs/compliance/` (borrador) | **Ninguna existe**. Hay matriz de controles, brechas, políticas en borrador y exportación de evidencia firmada. |

## Núcleo: oficinas, agentes y modelos

| Módulo | Dónde está | Estado |
|---|---|---|
| Árbol de departamentos y subdepartamentos, oficina General, mover ramas | `backend/internal/{offices,orgchart,positions,reorg,branch,directory}`, `frontend/src/components/{office,offices,department-home}` | Hecho |
| Tres niveles de vista (empleado, líder, dirección) y funciones asignables | `backend/internal/{roles,auth}`, `frontend/src/app/(app)/{asistente,departamento,empresa,direccion}` | Hecho |
| Agentes, runtime, planes y trabajo en paralelo | `agent-runtime/app/*`, `backend/internal/application` | Hecho en simulación. **Parcial** con IA real: probado menos que la simulación. |
| Proveedores de modelo (OpenAI, Anthropic, Gemini, DeepSeek, Kimi, `custom`), orden, respaldo, política de datos | `agent-runtime/app/providers.py`, `backend/internal/{byok,policy}` | Hecho. `agent-runtime/constraints.txt` fija las versiones de producción. |
| Chat del empleado con una sola entrada y enrutamiento | `docs/architecture/chat-routing.md`, `frontend/src/app/(app)/asistente` | Hecho |
| Memoria, archivos y búsqueda con citas | `backend/internal/{memory,docindex,drive,filecomments}` | Hecho |

## Gobierno, trazabilidad y datos

| Módulo | Dónde está | Estado |
|---|---|---|
| Aprobaciones, matriz de autoridad, separación de funciones, plazos | `backend/internal/{approvalprofiles,approvalsla,extapproval,exceptional,governance}` | Hecho |
| Clases de riesgo (leer, borrador, escribir, destruir) | `backend/internal/riskallow`, `docs/architecture/governance.md` | Hecho |
| Interruptor de parada y solo lectura | `backend/internal/{controls,auth}` | Hecho |
| Presupuestos con avisos, aprobar excedente o detener | `backend/internal/{budgetcaps,chargeback}` | Hecho |
| Entornos y Centro de evaluaciones | `backend/internal/{promotion,evalcenter,employeetest}` | Hecho |
| Traza, registro encadenado por hashes, un registro por ejecución | `backend/internal/{audit,sessiontrace,tracectx,evidence}` | Hecho. La cadena no se firma ni se ancla fuera de forma automática. |
| Envío al SIEM (OTLP, syslog CEF, webhook firmado) | `backend/internal/siem` | **Parcial**: probado con receptores simulados. |
| DLP y enmascarado, retención cero, región | `backend/internal/{dlp,dataguard,piimode}`, `agent-runtime/app/{pii,redact}.py` | Hecho |
| Llave propia (BYOK) en un KMS de la nube | `backend/internal/{byok,kms,vault}` | **Solo simulado** para AWS, Google Cloud, Azure y Vault transit. |
| Seguridad por filas (RLS) | Migraciones y almacenes de cada paquete | Hecho; se comprueba con `TEST_DATABASE_URL`. |
| RGPD por persona (descargar, exportar, borrar) | `backend/internal/{tenantdata,legalhold,docretention}` | Hecho |

## Identidad

| Módulo | Dónde está | Estado |
|---|---|---|
| SSO por OIDC y dominios verificados | `backend/internal/sso` | **Solo simulado** (sin un proveedor de identidad real de un cliente). |
| SSO por SAML 2.0 | `backend/internal/sso/saml*.go` | **Solo simulado**.  |
| SCIM de usuarios y grupos, directorio | `backend/internal/{scim,directory}` | **Solo simulado** |
| Revisiones de acceso, externos con fecha de fin | `backend/internal/{accessreview,tenure}` | Hecho |

## Canales y API

| Módulo | Dónde está | Estado |
|---|---|---|
| Slack (mención, mensaje directo, `/workforce`, aprobar desde el mensaje) | `backend/internal/slackapp` | **Solo simulado** |
| Microsoft Teams y complementos de Word, Excel, PowerPoint y Outlook | `backend/internal/m365`, `frontend/src/app/office-addin`, `docs/runbooks/microsoft-365.md` | **Solo simulado** |
| Complemento de Gmail (solo borradores, nunca envía) | `backend/internal/gmailaddon`, `integrations/google-workspace-addon` | **Solo simulado** |
| API pública con OAuth y PKCE, claves de prueba, OpenAPI 3.1 | `backend/internal/{publicapi,sandbox}`, `frontend/src/app/(app)/desarrolladores` | Hecho en lo propio; sin aplicación de un cliente real. |
| Webhooks firmados | `backend/internal/webhooks` | Hecho |
| SDK de TypeScript y de Python | `sdk/ts`, `sdk/python` | **Parcial**: probados con un servidor falso. |
| SharePoint, OneDrive y Google Drive con los permisos de cada persona | `backend/internal/{extdocs,drive}` | **Solo simulado** |
| Correo entrante por departamento, widget de intranet | `backend/internal/{inboxes,portal,channels}` | Hecho |
| WhatsApp | No existe | **Falta** (fuera por decisión del dueño). |

## Capacidades

| Módulo | Dónde está | Estado |
|---|---|---|
| Constructor sin código «Crear un agente» (propuesta del empleado, aprobación del líder, prueba con datos de práctica) | `backend/internal/agentbuilder`, `backend/internal/api/agent_builder.go`, `frontend/src/components` (pantalla `builder`) | Hecho; probado con archivos y datos de ejemplo, no con los agentes reales de una empresa. |
| Importador de GPTs personalizados, Copilot Studio, manifiestos de M365, Gems y bibliotecas de prompts (nada se activa al importar) | `backend/internal/agentimport` | Hecho; **solo simulado** frente a archivos reales de cada plataforma. |
| Pruebas de seguridad automáticas (red-team): 36 ataques es/en/pt, umbral para promover, repetición al cambiar, exportación PDF/CSV | `backend/internal/redteam`, `backend/internal/api/redteam.go`, `frontend/src/lib/redteamLogic.ts` | Hecho; el juez opcional con el modelo de la empresa **no se ha medido con un modelo real**. No sustituye una prueba de penetración externa. |

Resto de capacidades:

| Módulo | Dónde está | Estado |
|---|---|---|
| 16 kits por profesión y 93 habilidades nuevas | `backend/internal/capkits/data/kits`, `backend/internal/skills` | Hecho. Los kits de ingeniería, ciencia y análisis de datos aún no son un departamento del catálogo (kits «pendientes»). |
| Catálogo de 32 perfiles de conexión y «Añadir a mi empresa» | `backend/internal/capkits/data/catalog`, `frontend/src/app/(app)/catalogo` | **Solo simulado**: son configuración; ninguno se probó contra el sistema real. |
| Reglas empresa, departamento y agente (gana la más estricta), guardas, historial | `backend/internal/capkits`, `backend/internal/api/capabilities.go`, `frontend/src/components/capabilities` | Hecho |
| Catálogo de agentes compartidos entre departamentos | `backend/internal/agentcatalog` | Hecho |
| MCP propio de la empresa, base de datos, fuente de API genérica, buzones de datos | `backend/internal/{connections,connectors}`, `connector/` | Hecho; conectores de producto concreto **solo simulados**. |

## Los 13 departamentos

Finanzas, Tesorería, Compras, RR. HH., Legal, Cumplimiento y Auditoría interna, Ventas, Atención, Marketing, Operaciones, Calidad y EHS, TI y Dirección/PMO. Todos pasan la prueba de completitud de `backend/internal/deptcomplete`; el análisis de lo obligatorio está en `docs/auditoria-negocio/2026-12-14-completitud-por-departamento.md` y los de cada grupo en `docs/auditoria-negocio/departamentos/`.

| Departamento | Dónde está | Estado |
|---|---|---|
| Finanzas (CFDI/Facturae, extractos, conciliación, pólizas, cierre, FP&A) | `backend/internal/{finrules,cfdi,bankstmt,recon,reconreview,polizas,contelec,finreport,deptops}` | Hecho con datos de ejemplo |
| Tesorería | `backend/internal/treasuryops` | Hecho con datos de ejemplo |
| Compras (triple conciliación, autoridad, proveedores, contratos marco) | `backend/internal/{procurement,erpprofiles}` | Hecho; perfiles ERP **solo simulados** (Ariba, Coupa, Jaggaer…). |
| RR. HH. y Legal | `backend/internal/hrlegal` | Hecho; firma electrónica y HRIS/ATS **solo simulados**. |
| Cumplimiento y Auditoría interna | `backend/internal/grcops` | Hecho con datos de ejemplo |
| Ventas y Atención | `backend/internal/{salesops,cases,pricelist,crmsync}` | Hecho; CRM **solo simulado**. |
| Marketing y Dirección/PMO | `backend/internal/{contentops,directionops}` | Hecho con datos de ejemplo |
| Operaciones y TI | `backend/internal/opsit` | Hecho; traspaso a ServiceNow, Jira y Freshservice **solo simulado**. |
| Calidad y EHS | `backend/internal/{quality,qehsops}` | Hecho; lectura de fotos (OCR) **solo simulada**. |

Todos son **parciales en un sentido**: están probados con pruebas automáticas y datos de ejemplo (formatos y normas de México y España) y no se han validado con los equipos reales de una empresa.

## Adopción y vistas

| Módulo | Dónde está | Estado |
|---|---|---|
| Mi plantilla (el Excel o Word propio del departamento) | `backend/internal/doctemplate`, `frontend/src/components/dept/DeptTemplates.tsx` | Hecho |
| Glosario por departamento y país | `backend/internal/glossary` | Hecho |
| Ciclos con fechas en días hábiles y festivos | `backend/internal/cycles`, `frontend/src/components/department-home/CalendarTab.tsx` | Hecho; el calendario de algunos países es preliminar. |
| Formularios guiados | `frontend/src/components/automation/GuidedForm.tsx`, `backend/internal/opsit/forms.go` | Hecho |
| Primera semana, modo práctica, criterios de éxito, campeón | `backend/internal/{deptstart,demodata}`, `frontend/src/components/department-home/StartTab.tsx` | Hecho |
| «(?)» de ayuda en los conceptos | `frontend/src/components/concepts` | Hecho (registro de 99 conceptos en español, inglés y portugués). |
| Vista de campo `/campo` (foto a tabla, voz, borradores cifrados) | `frontend/src/components/opsit/FieldView.tsx`, `backend/internal/{opsit,voice}` | **Parcial**: sin probar en dispositivos ni conexiones de planta; la lectura de fotos y la voz usan el runtime. |
| Tareas propias programadas desde el chat | `backend/internal/mytasks`, `frontend/src/components/automation/MyScheduledTasks.tsx` | Hecho |
| Oficina en 3D | `frontend/src/components/office` | Hecho |
| Textos del servidor como códigos en español, inglés y portugués | `frontend/src/lib/i18n`, `frontend/src/lib/errors.ts` | Hecho |

## Pendientes que necesitan al dueño

1. Probar con cuentas reales, una por una, lo marcado **Solo simulado** (empezando por Microsoft 365, Slack, SAML/OIDC y un KMS). Los runbooks están en `docs/runbooks/`.
2. Decidir el diseño de la licencia on-premise y de la edición instalable (ver `docs/competitive-review-2026-12-onprem-y-siguientes.md`).
3. Cuando entre a `main` la edición on-premise, añadirla aquí y al sitio (`landing/`); hoy el sitio dice «en preparación».
