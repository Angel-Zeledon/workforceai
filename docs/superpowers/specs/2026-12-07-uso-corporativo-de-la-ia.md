# Cómo usa la IA un corporativo y qué le falta a la app

Fecha: 2026-12-07. Tipo: análisis, sin cambios de código. Motivo: el dueño siente que falta enfocar la app en cómo una empresa con departamentos usa la IA en el día a día (`CLAUDE.md`).

## Cómo leer este documento

- **Calificación**: `funciona` = existe el agente, la habilidad, la entrada de datos, la salida y la aprobación, y se puede hacer de punta a punta hoy. `a medias` = hay piezas, pero falta algo que se dice en la fila. `no existe` = no encontré nada en el código.
- **Evidencia de uso real** (internet): son resúmenes de búsqueda, no leí las páginas completas. Casi todo es de los propios proveedores o de encuestas patrocinadas; sirve para saber qué se pide, no para medir ahorros. Marca: [proveedor], [encuesta], [consultora].
- **Evidencia del código**: ruta y línea. «No encontré» significa que busqué y no apareció.
- **Regla de v1**: nada de integraciones de un proveedor (Slack, Gmail, Salesforce…). Las entradas son archivos, buzones de datos, conexiones propias de la empresa (API, base de datos de solo lectura, MCP propio). Las salidas son archivos en el departamento, avisos y acciones con aprobación.

## 0. Lo primero que hay que saber (5 hallazgos)

1. **Los agentes trabajan sobre archivos, no sobre sistemas.** Las etiquetas `ats`, `ledger`, `contract_review`, `bi`, `inventory`, `planner` son nombres sin motor propio (`backend/internal/roles/roles.go:128-141`); las herramientas simuladas que existen son correo, calendario, CRM, documentos, hoja y calculadora (`backend/internal/tools/fake_common.go:12-35`). En la práctica un agente lee y escribe archivos del departamento, usa sus habilidades y, si la empresa las conectó, sus conexiones propias. Eso es suficiente para casi todo lo de abajo, pero el producto lo vende como «puestos» y no como «flujos de trabajo».
2. **Cada departamento está sellado, y eso rompe los flujos que cruzan departamentos.** Una petición solo usa agentes que trabajan para la oficina desde donde se pidió (`backend/internal/application/office_scope.go:14-31` y `:73-93`). Las plantillas de flujo más típicas de un corporativo (`propuesta`, `nuevo cliente`, `ingreso de empleado`, `selección de proveedor`, `revisión de contrato`) usan agentes de Ventas, Legal, Contabilidad y Operaciones a la vez (`backend/internal/catalog/data/workflows/*.json`), así que solo se pueden correr desde General. «Pedir a otro departamento» está anotado como pendiente (`docs/architecture/equipos-oficinas.md:304`) y compartir un archivo nunca puede ir a General (`backend/internal/drive/shares.go:209`).
3. **Nadie de fuera puede preguntarle a RR. HH. sus políticas.** El agente de un catálogo se contrata de nuevo en el departamento que lo pide y no lleva archivos ni memoria (`backend/internal/agentcatalog/catalog.go:11-13`); lo único legible por todos es `/Shared` (`docs/architecture/drive.md:15`), sin dueño ni vigencia. La pregunta #1 de un empleado («¿cuántos días de vacaciones tengo?») hoy no tiene un camino limpio.
4. **El catálogo de habilidades es más rico que lo que cada puesto trae puesto.** Hay 118 habilidades en español (`backend/internal/skills/builtin/es`), pero cada rol solo trae 3 a 8 por defecto. Ejemplos: RR. HH. no trae `candidate-screening` ni `interview-questions` (`roles/templates/hr.json:139`); Ventas no trae `lead-qualification`, `quote-builder` ni `sales-call-prep` (`sales.json:149`); Contabilidad no trae `expense-report-review` ni `payment-reminder` (`accounting.json:134`); Operaciones no trae `purchase-order-draft` ni `vendor-comparison` (`operations.json:128`). Es una mejora barata.
5. **Hay dos departamentos de corporativo sin puesto propio: Atención al cliente y Compras.** No hay rol de soporte ni de compras (13 plantillas en `backend/internal/roles/templates/`); las profesiones son legal, ventas, contabilidad, marketing, operaciones, RR. HH., dirección y educación (`roles/professions.go:31-40`). Solo contabilidad, legal, RR. HH. y educación traen árbol de carpetas; el resto recibe «Documentos» y «Políticas» (`roles/professions.go:73-100`). La vista simple del empleado solo reconoce cuatro puestos (`frontend/src/components/simple/SimpleHome.tsx:35`). Además, los equipos listos del catálogo son de pequeña empresa (tienda online, agencia, cobranza: `catalog/data/teams/*.json`).

Nota de coherencia con v1: las plantillas de rol recomiendan conexiones a Gmail, Calendar, LinkedIn, Slack y GitHub (`roles/roles.go:143-147`, y `recommended_connections` en cada plantilla). Para v1 convendría que recomienden solo formas genéricas (archivo, buzón, API propia, MCP propio).

---

## 1. Recursos humanos

Evidencia de uso real: RR. HH. pasó de 30 % a 43 % de adopción de agentes en un año [encuesta Zapier, https://zapier.com/blog/ai-agents-survey/]. El caso más repetido es el autoservicio del empleado: Salesforce dice que su agente de TI y RR. HH. resolvió 9 500 casos solo y bajó 50 % los tickets de RR. HH. [proveedor, https://www.salesforce.com/customer-stories/agentforce-for-hr-it/]; Microsoft ofrece un agente de autoservicio de empleado ligado a Workday, ServiceNow y SAP [proveedor, https://adoption.microsoft.com/files/copilot/FrontierProductScenarios.pdf]; Glean lo plantea igual [proveedor, https://www.glean.com/blog/ai-agents-enterprise].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Responder dudas de políticas de los empleados (vacaciones, gastos, permisos) | **a medias** | Hay agente `hr`, carpeta `Políticas` (`professions.go:81`) y búsqueda con citas que respeta permisos (`backend/internal/docindex/chunk.go:1-10`). Falta: que alguien de otro departamento pueda preguntar sin ver el resto de RR. HH.; fuente oficial con dueño y fecha de vigencia; «no sé, pásalo a una persona de RR. HH.» (cambios 1 y 5) |
| 2 | Preseleccionar CV contra un perfil | **a medias** | Existen `candidate-screening` e `interview-questions` en el catálogo de habilidades pero no vienen en el puesto (`hr.json:139`); entra por archivos o `candidatos.csv` de ejemplo; salida: tabla en el departamento. No hay ATS (etiqueta sin motor: `roles.go:129`). Nada sale a candidatos sin aprobación (correo solo con conexión; en v1 solo borradores) |
| 3 | Plan de ingreso de un empleado nuevo | **a medias** | Habilidad `onboarding-checklist` por defecto y flujo `employee_onboarding` (RR. HH., Operaciones, Contabilidad, Legal: `workflows/employee_onboarding.json`). Falta: correrlo desde RR. HH. con los agentes de los otros departamentos (hoy solo General) |
| 4 | Descripciones de puesto y plan de contratación | **funciona** | `job-description` por defecto y flujo `hiring_process`; carpeta `Reclutamiento`. La revisión legal de la oferta es un paso que cruza departamento (misma limitación) |
| 5 | Evaluaciones de desempeño y retroalimentación | **a medias** | `performance-review-draft` solo viene en el paquete del puesto «Gerente» (`backend/internal/positions/templates.go:20`), no en el agente de RR. HH. |
| 6 | Capacitación y plan de formación | **funciona** | `training-plan` por defecto; la ruta de capacitación con certificados ya existe (fuera de este análisis) |
| 7 | Entrevista de salida y análisis de clima | **a medias** | `exit-interview-summary` por defecto; el análisis de encuestas (`nps-feedback-analysis`) solo lo trae el rol de análisis (`analyst.json:123`) |
| 8 | Lista de nómina (sin ejecutar pagos) | **funciona** | `payroll-checklist`; los datos personales se vigilan con `backend/internal/sanitize/pii.go` |

## 2. Ventas

Evidencia: agentes de ventas para preparar llamadas, calificar leads, redactar propuestas y revisar que las redlines legales cumplan lo interno [proveedor Glean, https://www.glean.com/ai-agents/agent-library]; Salesforce muestra entrenador de ventas, cotizador y atención a leads [proveedor, https://www.salesforce.com/agentforce/use-cases/]; Microsoft cita un agente que simula las objeciones de precio del comprador [proveedor, https://adoption.microsoft.com/files/copilot/FrontierProductScenarios.pdf].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Preparar la llamada o la reunión con una cuenta | **a medias** | `account-plan` por defecto; `sales-call-prep` existe pero no viene. El CRM de la empresa solo entra como archivo, base de datos de solo lectura o MCP propio (el CRM interno es simulado: `tools/fake_common.go:17`) |
| 2 | Calificar y priorizar leads | **a medias** | `lead-qualification` no viene en el puesto (`sales.json:149`); entra por CSV (`pipeline.csv`) |
| 3 | Redactar propuestas y cotizaciones | **a medias** | `b2b-proposal` por defecto, `quote-builder` no. Flujo `proposal` suma precios (Contabilidad), términos (Legal) y capacidad (Operaciones) pero solo corre desde General |
| 4 | Correos de seguimiento y manejo de objeciones | **a medias** | `client-email` por defecto; `follow-up-sequence`, `objection-handling`, `cold-outreach-email` no. Sin conexión de correo (v1) el agente solo deja borradores |
| 5 | Revisión del pipeline y pronóstico | **a medias** | Rol de análisis (`pipeline.csv`, `metricas.csv`); falta que el líder lo deje programado cada lunes (los programados son solo de administrador: `api/orgconfig.go:37-40`) |
| 6 | Actas de llamadas y siguiente paso | **a medias** | Módulo de reuniones con actas (`backend/internal/meetings/service_minutes.go`); escribir en el CRM de la empresa pide API/MCP propio con aprobación |
| 7 | Que Legal revise el contrato de un cliente | **no existe** | No hay encargo de Ventas a Legal (`equipos-oficinas.md:304`); hay que compartir el archivo y avisar por fuera (cambio 2) |
| 8 | Revisar una solicitud de reembolso o escalar un caso | **funciona** | `refund-request-review` y `escalation-summary` por defecto |

## 3. Contabilidad y finanzas

Evidencia: finanzas pasó de 24 % a 41 % de adopción, el mayor salto [encuesta Zapier, https://zapier.com/blog/ai-agents-survey/]; el informe de OpenAI pone contabilidad y finanzas entre las funciones con mayor ahorro por mensaje [proveedor, https://openai.com/index/the-state-of-enterprise-ai-2025-report/]; Microsoft reporta 60 % menos tiempo de resolución en cobranza [proveedor, https://www.microsoft.com/en-us/worklab/ai-is-already-changing-work-microsoft-included]; McKinsey, vía Zoho, 4 % menos fuga en compras con validación automática de facturas y contratos [consultora, https://www.zoho.com/procurement/academy/ai-agents-in-procurement.html].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Revisar gastos y facturas contra la política | **a medias** | Flujo `expense_audit` y lectura de PDF; `expense-report-review` no viene en el puesto (`accounting.json:134`). Falta una cola de excepciones: lo normal pasa, lo raro espera a una persona |
| 2 | Conciliación bancaria | **a medias** | `bank-reconciliation` por defecto; extractos por buzón de datos (`backend/internal/inboxes/types.go:1-20`) o base de datos de solo lectura. No hay motor de cruce: lo hace el modelo con la hoja y, si hace falta código, cada ejecución pide aprobación (`roles.go:136-137`) |
| 3 | Cierre de mes | **funciona** | `month-end-close`, flujo `month_close`, equipo listo `month_close`, lista `checklist-cierre-mensual.md`; se puede repetir cada mes con una tarea programada (la crea un administrador) |
| 4 | Explicar variaciones contra presupuesto | **funciona** | `variance-analysis` por defecto; `budget-vs-actual` existe pero no viene |
| 5 | Cobranza y antigüedad de saldos | **funciona** | `accounts-receivable-aging`, flujo `collections`; los recordatorios (`payment-reminder`, no viene) salen como borrador |
| 6 | Propuesta de lista de pagos | **funciona** | `accounts-payable-run`; el pago jamás se ejecuta y las acciones de dinero exigen aprobación (`backend/internal/policy/config.go:107`; reglas por monto ya construidas) |
| 7 | Flujo de caja a 13 semanas | **funciona** | `finance_treasury`, `cash-flow-forecast`, `flujo-13-semanas.csv` |
| 8 | Presupuesto anual con aportes de otros departamentos | **a medias** | Flujo `budget_planning` (Ventas, Operaciones, RR. HH., Contabilidad) pero solo corre desde General; cada departamento no puede «aportar su parte» desde su oficina |

## 4. Legal

Evidencia: Microsoft publica el escenario de revisión de contratos y dice que un equipo legal respondió 32 % más rápido [proveedor, https://adoption.microsoft.com/scenario-library/finance/contract-review/]; PwC y Bain describen agentes que revisan contratos contra la guía aprobada y siempre con revisión humana en lo de alto riesgo [consultora, https://www.pwc.com/us/en/tech-effect/ai-analytics/agentic-ai-in-procurement.html]; Glean menciona documentación legal de autoservicio [proveedor]. Un caso de advertencia: una impugnación fue sancionada por citas inventadas por IA [consultora IBISWorld, https://www.ibisworld.com/blog/ai-agents-in-procurement-workflows/1/1126/].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Triaje de acuerdos de confidencialidad (NDA) que llegan de toda la empresa | **a medias** | Habilidad `nda-review` por defecto (`legal.json:136`). Falta la cola de entrada: que Ventas o Compras envíen y reciban semáforo (verde, amarillo, rojo) sin ver el resto de Legal (cambio 2) |
| 2 | Revisar un contrato contra la guía de la empresa («playbook») | **a medias** | `service-contract-review`, `contract-redline-summary`, lista de ejemplo `checklist-revision-contrato.md`. No hay un concepto de «guía de revisión» propia con posiciones aceptables y respaldo (cambio 6) |
| 3 | Memorandos y resúmenes de riesgo | **funciona** | `legal-memo`; herramienta web solo si la empresa la activa |
| 4 | Plazos y vencimientos | **a medias** | `legal-deadline-tracker`, carpeta `Plazos`; las alertas periódicas dependen de una tarea programada de administrador |
| 5 | Contratos de trabajo y revisión de oferta | **a medias** | `employment-contract-review`; el pedido nace en RR. HH. (cruza departamento) |
| 6 | Cumplimiento y privacidad | **a medias** | `compliance-checklist`, `privacy-policy-check`, `demand-letter` y `terms-of-service-summary` existen pero no vienen en el puesto |
| 7 | Retención legal y exportación | construido | Ya hecho (fuera de este análisis) |

## 5. Operaciones y compras

Evidencia: el uso más repetido en compras es comparar proveedores, validar facturas contra contrato y detectar desvíos [consultora Bain, https://www.bain.com/tr/insights/how-agentic-ai-will-rewire-procurement/; PwC y IBM en las mismas búsquedas]; operaciones es el segundo departamento con más agentes (47 %) [encuesta Zapier].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Solicitud de compra con aprobación por monto | **a medias** | Aprobaciones por monto ya existen; falta la solicitud como formulario con campos obligatorios (qué, cuánto, centro de costo, proveedor) y su ruta (cambio 2). Hay `purchase-order-draft` pero no viene (`operations.json:128`) |
| 2 | Comparar cotizaciones y elegir proveedor | **a medias** | Flujo `supplier_selection` (Operaciones, Contabilidad, Legal, análisis) solo desde General; `supplier-evaluation` y `rfq-request` por defecto; `vendor-comparison` no |
| 3 | Reabastecimiento e inventario | **a medias** | `inventory-reorder-plan`; los datos de existencias entran por buzón o base de datos de solo lectura (la etiqueta `inventory` no tiene motor) |
| 4 | Procedimientos operativos (SOP) y continuidad | **funciona** | `sop-writer`, `business-continuity-plan`, `risk-register` |
| 5 | Seguimiento de entregas y retrasos | **a medias** | `shipping-delay-notice`; el seguimiento diario requiere una tarea programada |
| 6 | Cruce de tres documentos (orden, recepción, factura) | **no existe** | No encontré flujo ni habilidad; es el control típico de compras con Contabilidad (cambio 11) |
| 7 | Alta y evaluación de proveedor nuevo (documentos, riesgo) | **no existe** | No hay un flujo de alta de proveedor con revisión de Legal y Contabilidad |

## 6. Atención al cliente

Evidencia: es el departamento con más agentes en producción (49 %) [encuesta Zapier, https://zapier.com/blog/ai-agents-survey/]; 78 % de las empresas los usan en soporte [encuesta Cloudera, citada en la misma búsqueda]; Deloitte lo ve como donde más impacto tendrán [consultora].

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Redactar respuestas a clientes con la base de conocimiento | **a medias** | Habilidades `support-reply`, `faq-builder`, `knowledge-base-article` existen, pero **no hay rol de soporte** ni equipo; la vista del empleado lo trata como «genérico» (`SimpleHome.tsx:35`) |
| 2 | Recibir tickets por correo y clasificarlos | **a medias** | Buzón de correo reenviado que arranca trabajo, con aprobación de toda acción (`backend/internal/inboxes/email.go:17-30`, `trigger.go:12-14`). No hay ticket con prioridad, plazo (SLA) ni estado |
| 3 | Resumen para escalar a otro departamento | **a medias** | `escalation-summary` (viene en Ventas); no hay encargo al otro departamento |
| 4 | Quejas y compensaciones | **a medias** | Flujo `customer_complaint` (Operaciones, Contabilidad, Legal, Ventas) solo desde General; `complaint-handling` no viene |
| 5 | Análisis de encuestas de satisfacción | **a medias** | `nps-feedback-analysis` solo en el rol de análisis |
| 6 | Artículos de ayuda a partir de casos resueltos | **a medias** | `knowledge-base-article`; falta publicarlos en una fuente oficial (cambio 5) |
| 7 | Que el cliente final hable con el agente | **no existe** | El portal del cliente es solo lectura de un proyecto (`docs/architecture/client-portal.md:1-5`). Voz está apagada por decisión del dueño |

## 7. Dirección

Evidencia: Microsoft y Anthropic describen que la dirección usa la IA sobre todo para resúmenes, preparación de juntas y seguimiento de metas [proveedor, https://claude.com/resources/guides/the-2026-state-of-ai-agents-report/research-insights-part-ii-going-deeper; https://blogs.microsoft.com/blog/2026/10/27/the-platform-approach-to-becoming-frontier/]. El panel de dirección, la adopción, los presupuestos y las reglas de aprobación ya están construidos y no se repiten aquí.

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Resumen semanal de lo que pasó en cada departamento | **a medias** | Flujo `daily_briefing`, resumen «mientras no estabas» (`backend/internal/away/summary.go`). Falta un resumen semanal por departamento escrito por el líder y consolidado para dirección |
| 2 | Preparar junta o consejo | **a medias** | `board-meeting-pack`, `investor-update`, `quarterly-business-review` existen; el rol de análisis solo trae el último (`analyst.json:123`) |
| 3 | Revisión trimestral con cifras de todos | **a medias** | Flujo `quarterly_review`; cada departamento privado no entrega sus cifras a dirección sin compartir (no se puede compartir a General: `shares.go:209`) |
| 4 | Metas y OKR | **funciona** | Módulo de metas y `okr-planning` |
| 5 | Decisiones y actas | **funciona** | `decision-log`, `meeting-minutes` en el asistente |
| 6 | Pregunta transversal («¿cuántas contrataciones abiertas hay en la empresa?») | **no existe** | Un administrador no lee el contenido de un departamento privado (`2026-11-09-empresa-departamentos-design.md` sec. 4.1). Faltan cifras que cada líder publique hacia dirección |

## 8. Oficina General

La General es la oficina de toda la empresa (`CLAUDE.md`).

| # | Caso de uso real | Calificación | Qué hay y qué falta |
|---|---|---|---|
| 1 | Asistente para la empresa entera | **funciona** | Rol `assistant` (`assistant.json`) |
| 2 | Reglas y tono de la empresa | construido | «Cómo trabajamos» ya hecho |
| 3 | Preguntas frecuentes de toda la empresa (viajes, TI, beneficios) | **a medias** | Solo `/Shared` sin dueño, vigencia ni «no sé»; ver cambios 1 y 5 |
| 4 | Pedidos que mueven varios departamentos | **a medias** | Los flujos de la sección 0, punto 2, corren desde General; no pasan por la aprobación de cada líder |
| 5 | Comunicados, agendas, eventos | **funciona** | `meeting-agenda`, `event-plan`, flujo `event_planning` |

---

## 9. Lo que cruza departamentos

| Patrón | Calificación | Evidencia en la app | Qué falta |
|---|---|---|---|
| Un departamento pide algo a otro (Ventas a Legal, Compras a Contabilidad) | **no existe** | `equipos-oficinas.md:304`; solo se puede compartir un archivo en solo lectura con aprobación (`shares.go`, nunca a General: `:209`) | Encargo con archivos, plazo, estado, cola y aprobación del líder del que recibe |
| Flujo de varios pasos que usa agentes de varios departamentos | **a medias** | 15 plantillas (`catalog/data/workflows`); solo desde General (`office_scope.go:73-93`) | Lanzarlo desde un departamento y que cada paso caiga en la cola del departamento correspondiente |
| Conocimiento de la empresa con permisos | **a medias** | Búsqueda con citas que filtra permisos antes de ordenar (`docindex/chunk.go:1-10`), `/Shared` | Fuente oficial con dueño y vigencia, ventanilla para preguntar sin entrar al departamento |
| Trabajo recurrente | **a medias** | Tareas programadas de plantillas, solo administrador (`api/orgconfig.go:37-40`, `application/orgconfig.go:58-70`); rituales (`rituals/rituals.go`) | Que un líder y un empleado programen «cada lunes…» en texto libre, con aprobación como el resto |
| Aprobaciones | **funciona** | Reglas por monto y por doble aprobación, ausencias y suplentes (ya construido) | Nada nuevo aquí |
| Entrada de un empleado nuevo a la IA | **a medias** | Vista simple, recorrido, capacitación con certificado (ya construido); puesto por profesión al invitar (`api/teams.go:25-27`) | «Kit del primer día» por departamento: 3 pedidos de ejemplo de su trabajo, quién es su líder, qué agentes tiene |
| Admisión por TI y seguridad | **a medias** | SSO y SCIM (`backend/internal/sso/`, `scim/`); SCIM solo expone tres grupos de rol, no departamentos (`scim/service.go:362-365`); sin residencia de datos y con llave del cliente en parcial (`docs/architecture/enterprise-and-ecosystem-roadmap.md:106-107`) | Grupos de la empresa a departamentos; ficha descargable para auditores; modelo permitido por departamento |
| Despliegue departamento por departamento | **no existe** | No encontré pantalla ni estado de piloto | Etapas por departamento (preparar, piloto, abierto) con lista de verificación |

---

## 10. Top 12 de cambios

Criterio: que la app se sienta hecha para departamentos de una empresa y no para un equipo suelto. Tamaño: S = días, M = 1 a 3 semanas, L = más de 3. Nada de lo ya hecho o en marcha (panel de dirección, adopción, presupuestos, editor de reglas, delegación a líderes, MCP propio por herramienta, biblioteca de pedidos, memoria personal, cupo por persona, pulgares, «Cómo trabajamos», responsable del agente, catálogo de agentes, retención legal, capacitación).

| # | Cambio | Qué vería la persona | Vista | Por qué le importa a un corporativo | Tamaño | Archivos que toca |
|---|---|---|---|---|---|---|
| 1 | **Ventanilla del departamento**: un agente que cualquier empleado puede consultar y que solo responde con la carpeta «Publicado para toda la empresa» de ese departamento; si no sabe, abre una consulta para una persona del departamento | El empleado de Ventas abre «Preguntar a RR. HH.», recibe respuesta con cita y fecha, o «lo pasé a una persona» | empleado, líder (cola de consultas), dirección | El autoservicio de empleado es el primer caso en RR. HH. y TI: 50 % menos tickets reportado por Salesforce [https://www.salesforce.com/customer-stories/agentforce-for-hr-it/]; Microsoft y Glean lo ofrecen igual | L | `backend/internal/agentcatalog/catalog.go`, `application/office_scope.go`, `docindex/`, `drive/` (carpeta publicada), `api/home.go:23-31`, `frontend/src/components/simple/SimpleHome.tsx`, `components/dept/DepartmentDrive.tsx` |
| 2 | **Pedir a otro departamento**: encargo con formulario (qué, para cuándo, archivos), cola en el departamento que recibe, respuesta con sus permisos y aprobación de su líder | Ventas pulsa «Pedir a Legal: revisar contrato», adjunta, ve estados (recibido, en revisión, entregado) y recibe el semáforo | empleado, líder | Es el movimiento diario entre áreas (contratos, NDA, compras, altas); Microsoft y Glean lo muestran en revisión de contratos [https://adoption.microsoft.com/scenario-library/finance/contract-review/] | L | `backend/internal/offices/`, `drive/shares.go`, `application/office_scope.go`, `api/needs_you.go`, nueva ruta de encargos, `frontend/src/components/dept/` (nuevo diálogo y cola), `docs/architecture/equipos-oficinas.md:304` |
| 3 | **Departamentos listos para corporativo**: al crear un departamento se elige RR. HH., Ventas, Finanzas, Compras, Legal, Atención al cliente o Dirección, y trae agentes, habilidades completas, carpetas, 3 pedidos de ejemplo y tareas sugeridas (apagadas) | El líder crea «Compras» y ya tiene agente, árbol de carpetas y sus primeras tres tareas | líder, dirección | Hoy faltan habilidades por puesto (hallazgo 4), carpetas para Ventas, Operaciones y soporte (hallazgo 5) y los equipos listos son de tienda y agencia; sin esto la primera demostración se ve genérica | M | `backend/internal/roles/templates/*.json` (`default_skills`), `roles/professions.go:31-100`, `catalog/data/teams/*.json`, `officetemplates/`, `positions/templates.go`, `frontend/src/components/teams/` |
| 4 | **Rol y flujo de Atención al cliente**: rol propio, buzón de correo con triaje (categoría, prioridad, respuesta sugerida), resumen para escalar y respuesta aprobada por una persona | El líder ve una cola de casos con prioridad y respuesta propuesta; aprueba o edita | líder, empleado | Es el departamento con más agentes en producción (49 %) [https://zapier.com/blog/ai-agents-survey/] y hoy no tiene rol | M | nuevo `roles/templates/support.json`, `roles/professions.go`, `inboxes/trigger.go`, `skills/builtin/es/{support-reply,complaint-handling,faq-builder,escalation-summary}`, `SimpleHome.tsx:35` |
| 5 | **Conocimiento oficial con dueño y vigencia**: marcar un documento como versión oficial, con responsable, fecha de revisión y aviso al vencer; las respuestas siempre citan nombre y fecha | El líder ve «3 políticas por vencer»; el empleado ve «Política de viajes, vigente desde 2026-09» | líder, empleado | Una respuesta sin fuente confiable es el primer freno de Legal y RR. HH.; Glean basa su venta en permisos y fuente comprobada [https://docs.glean.com/administration/insights/agents] | M | `backend/internal/docindex/`, `drive/` (metadatos), `api/drive.go`, `frontend/src/components/dept/DepartmentDrive.tsx`, `components/files/` |
| 6 | **Revisión contra la guía de la empresa («playbook»)**: cada departamento sube su guía (por ejemplo, la de contratos de Legal o de condiciones de Compras) y los agentes devuelven tabla fija (cláusula, postura, desvío, riesgo, texto sugerido) con semáforo | Legal sube su guía una vez; cada NDA recibe semáforo y tabla en el mismo formato | líder, empleado | Es el caso de Legal y Compras que más repiten PwC, Bain y Microsoft: revisar contra la guía aprobada y con revisión humana | M | `backend/internal/skills/builtin/es/{nda-review,service-contract-review,contract-redline-summary}`, `roles/templates/legal.json`, `api/skills.go`, `frontend/src/components/skills/` |
| 7 | **Flujos que cruzan departamentos, lanzados desde un departamento**: cada paso cae en la cola del departamento que le toca, con la aprobación de su líder | El líder de RR. HH. lanza «Ingreso de empleado» y ve qué paso espera a Legal, Operaciones o Contabilidad | líder, dirección | Las 15 plantillas ya existen y son lo más corporativo del producto, pero solo corren desde General (hallazgo 2) | M | `backend/internal/projects/templates_service.go`, `application/office_scope.go:73-93`, `catalog/data/workflows/*.json`, `components/templates/TemplateRunDialog.tsx` (depende de 2) |
| 8 | **Tareas recurrentes en texto libre para líderes y empleados** («cada lunes, resume los casos abiertos») | Se pide en el chat o en el departamento; aparece en «Programadas» con pausa y aprobación igual que el resto | empleado, líder | Lo piden ChatGPT y Copilot como tareas; hoy solo un administrador programa plantillas (`api/orgconfig.go:37-40`); sirve a cierres, pronósticos y seguimiento de plazos | M | `backend/internal/application/orgconfig.go:58-70`, `scheduler`, `api/orgconfig.go`, `frontend/src/components/onboarding/OrgConfigPanel.tsx`, chat del empleado |
| 9 | **Despliegue por departamento**: etapas (preparar, piloto, abierto) con lista de verificación (agentes listos, conocimiento cargado, reglas, prueba de empleado aprobada, ruta de capacitación) | Dirección ve «Legal: piloto con 4 personas; Compras: preparando» y qué falta para abrir | dirección, líder | Así adoptan las empresas: por áreas, con piloto y medición; Microsoft lo llama transformación por funciones [https://adoption.microsoft.com/files/copilot/FrontierFirmPlaybook.pdf] | M | `backend/internal/api/direction*.go`, `offices/`, `employeetest/`, `academy/`, `frontend/src/components/direction/` |
| 10 | **Grupos de la empresa a departamentos**: los grupos del directorio de la empresa (por SCIM o inicio de sesión) fijan departamento, líder y agentes; quien cambia de área se mueve solo | TI marca «grupo Finanzas = departamento Finanzas»; el empleado nuevo llega a su departamento sin invitación manual | dirección (TI) | Es lo que el área de TI pide para aceptar la herramienta; Dust y ChatGPT lo hacen [https://docs.dust.tt/docs/access-controls-and-permissions] | M | `backend/internal/scim/service.go:362-365`, `sso/autojoin.go`, `offices/`, `api/teams.go`, `frontend/src/components/admin/` |
| 11 | **Conciliación y cruce con lista de excepciones**: cruce de banco y libro, y de orden, recepción y factura; lo que cuadra pasa, lo raro espera a una persona con motivo | El contador ve «412 cuadran, 9 excepciones» y decide solo las 9 | líder, empleado | Finanzas es donde más crece la adopción (24 % a 41 %) y la fuga en compras baja con validación automática [https://www.zoho.com/procurement/academy/ai-agents-in-procurement.html] | M | `backend/internal/invoicepnl/`, `skills/builtin/es/bank-reconciliation`, `inboxes/`, `connections/database/`, `frontend/src/components/files/` |
| 12 | **Paquete para TI y cumplimiento**: ficha descargable (a dónde van los datos, qué modelo, retención, SSO, auditoría, parada de emergencia) y modelo permitido por departamento | TI descarga la ficha en un clic; Legal y RR. HH. pueden fijar un modelo distinto al de Ventas | dirección (TI) | Es lo que se pide en todo cuestionario de seguridad; Claude y Microsoft ya publican su centro de seguridad; sin ficha la venta se frena [https://claude.com/blog/claude-enterprise-security-updates] | M | `backend/internal/governance/`, `api/modelpolicy.go`, `frontend/src/components/security/SecurityCenter.tsx`, `components/settings/ModelProviderSettings.tsx`, `docs/architecture/enterprise-and-ecosystem-roadmap.md:106-107` |

Orden sugerido: 3 y 4 son rápidas y se notan en la primera demostración; 1, 2 y 5 son las que hacen que se sienta producto para departamentos; 7 depende de 2; 10 y 12 abren la puerta de compras de TI.

## 11. Fuentes (consultadas 2026-12-07)

Solo vi resúmenes de búsqueda, no páginas completas. Las cifras son de proveedores y encuestas patrocinadas.

- Encuesta Zapier de agentes por departamento: https://zapier.com/blog/ai-agents-survey/ y https://www.cfodive.com/news/finance-teams-ramp-agentic-ai-adoption-zapier-survey/874855/
- Informe de OpenAI, estado de la IA empresarial 2025: https://openai.com/index/the-state-of-enterprise-ai-2025-report/
- Microsoft, escenarios por función y libro de la empresa «Frontier»: https://adoption.microsoft.com/files/copilot/FrontierProductScenarios.pdf , https://adoption.microsoft.com/files/copilot/FrontierFirmPlaybook.pdf , https://adoption.microsoft.com/scenario-library/finance/contract-review/ , https://www.microsoft.com/en-us/worklab/ai-is-already-changing-work-microsoft-included
- Glean, agentes por función: https://www.glean.com/blog/ai-agents-enterprise , https://www.glean.com/ai-agents/agent-library , https://docs.glean.com/administration/insights/agents
- Salesforce Agentforce: https://www.salesforce.com/agentforce/use-cases/ , https://www.salesforce.com/customer-stories/agentforce-for-hr-it/
- Compras y contratos: https://www.pwc.com/us/en/tech-effect/ai-analytics/agentic-ai-in-procurement.html , https://www.bain.com/tr/insights/how-agentic-ai-will-rewire-procurement/ , https://www.zoho.com/procurement/academy/ai-agents-in-procurement.html , https://www.ibisworld.com/blog/ai-agents-in-procurement-workflows/1/1126/
- Anthropic, estado de los agentes 2026: https://claude.com/resources/guides/the-2026-state-of-ai-agents-report/research-insights-part-ii-going-deeper
- Para TI y seguridad: https://claude.com/blog/claude-enterprise-security-updates , https://docs.dust.tt/docs/access-controls-and-permissions (también en `docs/competitive-review-2026-12-corporativo.md`)
- No encontré cifras de uso por departamento para Legal ni Ventas; esas filas se apoyan en descripciones de producto, no en encuestas.
