# Revision competitiva 2026-11: confiabilidad, seguridad, aprobaciones y orquestacion

> Nota 2026-12-06: el producto ahora es solo para corporativos con varios departamentos (ver CLAUDE.md); lo que aquí se dice de una persona sola o de un negocio pequeño ya no aplica.

Fecha: 2026-11-30. Extiende `competitive-analysis.md` (2026-10-06) y `competitive-review-2026-10.md` (2026-10-12). No repite precios ni onboarding. Foco: confiabilidad, seguridad/permisos, aprobaciones humanas, memoria, multiagente, disparadores, integraciones y UX para no tecnicos.

Convenciones: [oficial] = pagina del proveedor leida (WebFetch) o resultado de busqueda que cita su pagina; [terceros] = prensa, blogs, foros, resenas; [no verificado] = no lo pude confirmar. La herramienta de busqueda devuelve resumenes, no paginas completas: varias fichas se apoyan en un solo resumen. No se probo ningun producto. Para Sintra y Marblism no encontre novedades de 2026 (la busqueda devolvio otro producto); no les invento nada.

---

## 1. Resumen (que cambio desde octubre y tendencias)

1. **La gobernanza de agentes se volvio categoria propia ("plano de control").** Microsoft Agent 365 (GA 2026-05-01, identidad Entra por agente, politicas de acceso condicional extendidas a agentes) [oficial: microsoft.com/security blog], ServiceNow AI Control Tower (descubrimiento, gobernanza, seguridad, observabilidad, kill switch; AI Gateway para agentes de terceros) [terceros: theregister, scworld], Google (Agent Identity, Agent Registry, Agent Gateway) [terceros: itbrief], Glean Protect [oficial: glean.com]. Todo es enterprise; nadie lo traduce a "tu PYME ve y controla a sus empleados IA".
2. **Reliabilidad = evals + monitoreo en produccion, ya GA en las grandes.** Copilot Studio Agent Evaluation GA 2026-03-31 con graders propios y API para CI/CD [oficial: techcommunity.microsoft.com]. Salesforce (Dreamforce 2026): Agent Optimizer GA octubre (lee sesiones de produccion, ordena patrones de fallo), Agent Health Monitoring GA (16+ metricas), Custom Scorers, A/B de agentes [oficial: salesforce.com/blog]. Contraste: **OpenAI retira Agent Builder y Evals a partir de hoy, 2026-11-30**, y reenvia al Agents SDK o a "Workspace Agents" en ChatGPT [oficial: openai.com/index/introducing-agentkit].
3. **La aprobacion humana pasa de "interruptor" a "politica por riesgo".** Beam la ata a confianza + impacto y recomienda aflojar solo cuando los evals lo respalden [oficial/terceros: beam.ai]. Copilot Studio: aprobar / aprobar la sesion / denegar por herramienta, en linea en Teams (roadmap "Sept-2026", sin confirmacion de GA; la fecha ya paso) [terceros: mc.merill.net]. Salesforce: agentes de larga duracion "piden check-in segun guardrails", GA noviembre 2026 [oficial]. Gumloop: owner decide que ven/hacen los usuarios; aprobacion por Slack o email [oficial/terceros].
4. **Anthropic entra directo al segmento PYME.** "Claude for Small Business" (2026-05-13): paquete de conectores y flujos en Cowork (QuickBooks, PayPal, HubSpot, Canva, DocuSign, Google Workspace, M365); el usuario inicia, aprueba el plan y firma antes de enviar/publicar/pagar; opcion de ejecutar de punta a punta cuando confie [terceros: axios, theregister; oficial: anthropic.com/news/claude-for-small-business, no leida completa]. Es el rival mas parecido en promesa ("nada sale sin tu OK"), aunque en ingles y sin oficina.
5. **Seguridad real, no solo promesas: los incidentes ya ocurrieron.** Salt Labs mostro que un solo email podia secuestrar a Manus (inyeccion indirecta; el sandbox tenia el token OAuth de Gmail; el guardrail pidio aprobacion despues de ejecutar el codigo) [terceros: darkreading, techradar]. Otro caso de instrucciones en proyecto compartido, corregido el 2026-09-16 [terceros: codeant.ai]. Zapier lanzo AI Guardrails (inyeccion, PII 30+ tipos, toxicidad) incluido en todos los planes, pero su propia ayuda admite que puede no detectar casos [terceros: businesswire, help.zapier.com].
6. **Triggers y automatizacion programada son estandar.** Dust (webhooks como triggers, Zendesk integrado, nov-2025) [oficial: docs.dust.tt], Gumloop (webhooks para agentes, Monday, Slack) [terceros], Relevance (triggers de Slack con aprobacion de herramientas desde Slack, 2026-01) [oficial], Google Agent Designer (agentes por horario/disparador con checkpoints) [terceros], Lindy (webhook, email, calendario, schedule; MCP y browser tasks desde 2026-11-20) [oficial changelog via busqueda].
7. **MCP es el pegamento por defecto, tambien hacia dentro**: Lindy se expone como servidor MCP a Claude/Codex (2026-11-20); Gumloop ofrece MCP alojado + tuneles a servidores privados; Zapier MCP empresarial con restricciones de accion por app [oficial/terceros].
8. **"AI coworker" dentro del chat de trabajo gana traccion**: Viktor (Slack, y Teams desde 2026-06-18) afirma 13,200+ workspaces, $75M de Accel y $100/mes por workspace [oficial propio: viktor.com; no verificado]. Su pagina no describe aprobaciones ni permisos; solo "SOC 2" y OAuth.
9. **Datos de mercado sobre confiabilidad (empresas, no PYME):** VB Pulse sep-2026: quienes dejan que agentes cambien cosas sin revision humana tienen el doble de fallos de cara al cliente; 80% de ellos reporta agentes que pasaron sus pruebas y luego fallaron [terceros: venturebeat.com]. No hay encuesta de PYME sobre fatiga de aprobacion ni inyeccion [no verificado].

---

## 2. Tabla de competidores (foco: confiabilidad, seguridad, HITL)

| Producto | Que hace mejor en el foco | Mecanismos concretos (seguridad / HITL / confiabilidad) | Debilidad |
|---|---|---|---|
| **Microsoft Copilot Studio + Agent 365** | Cadena completa enterprise: evals, identidad, red, auditoria | Evals con test sets y graders propios, API/CI-CD (GA 03-2026) [oficial]; aprobacion por herramienta con "aprobar sesion" (roadmap) [terceros]; AI approvals en agent flows [oficial]; Agent ID en Entra, proteccion de inyeccion de prompt a nivel de red (Entra Internet Access, GA 03-2026) [terceros: microsoft.com blog]; Agent 365 GA 05-2026, ~$15/usuario segun un solo tercero [no verificado] | Licenciamiento y creditos impredecibles (analisis previo); requiere ecosistema Microsoft; aprobacion por herramienta sin GA confirmado |
| **Salesforce Agentforce** | Observabilidad y mejora continua en produccion | Agent Optimizer (patrones de fallo), Health Monitoring 16+ metricas, Custom Scorers, A/B; agentes "Marshall" con rutas fijas deterministas; long-horizon con check-in segun guardrails (GA 11-2026); Trust Layer [oficial: salesforce.com/blog] | Todo dentro de Salesforce; sin anuncio para PYME en Dreamforce 2026 [oficial]; cifras de adopcion negativas vienen de terceros sesgados |
| **ServiceNow AI Agent Orchestrator + AI Control Tower** | Gobernanza transversal (tambien de agentes ajenos) | Inventario de agentes, kill switch, AI Gateway, integracion Veza (identidad) con re-scoping automatico cuando el proveedor cambia un modelo o agente; integracion con Agent 365 [terceros: theregister, scworld, techtarget] | Enterprise puro; no esta claro si agentes de terceros tienen la misma aplicacion de politicas que los nativos [terceros: foro ServiceNow] |
| **Google Gemini Enterprise (Agent Designer)** | Constructor no-code con checkpoints y gobernanza | Agentes por horario/disparador, nodos de aprobacion humana, Agent Identity/Registry/Gateway (evita enviar datos a destinos no aprobados), solo conectores/permisos aprovisionados por admin, bandeja "Inbox" de agentes [terceros: itbrief, computerworld; docs.cloud.google.com Workflow Builder] | "Se despliega en los proximos meses" (GA sin confirmar); un analista llama "no resuelto" a la supervision humana de agentes de dias de duracion [terceros] |
| **OpenAI AgentKit / Agent Builder** | Referencia de diseno: nodo "User approval", Guardrails modular open source, trace grading, datasets de evals | Lo anterior [oficial lanzamiento oct-2025] | **Se retira hoy 2026-11-30**: Agent Builder y Evals ya no disponibles; el reemplazo es codigo (Agents SDK) o Workspace Agents [oficial]. Lectura: la capa "constructor visual de agentes" no fue defendible para un proveedor de modelos |
| **Anthropic Claude Cowork / Managed Agents / for Small Business** | Aprobar el plan antes de enviar/publicar/pagar, permisos heredados del usuario, para PYME | RBAC de Cowork, permisos granulares MCP, limites de gasto por grupo, OpenTelemetry (04-2026) [terceros: 9to5mac, claude.com/blog]; "Connector tool approvals" [terceros]; Managed Agents (beta 04-2026) con sandbox y manejo de credenciales | Producto de escritorio/chat, un usuario ejecuta; tareas programadas dependen de la app abierta (analisis previo); sin oficina ni equipo con roles persistentes; no esta en espanol como eje |
| **Zapier Agents** | Cobertura (8,000+ apps) y guardrails baratos en todos los planes | AI Guardrails: bloqueo de inyeccion, PII 30+ tipos (bloquea o redacta), toxicidad; en Agents es "una herramienta que el agente debe llamar" (no obligatoria) [terceros: businesswire]; restricciones de accion por app (leer/actualizar contactos HubSpot, no borrar) y MCP empresarial (GA 04-2026) [terceros: itbrief]; disparador de email entrante propio de Zapier [terceros] | El guardrail depende de que el modelo lo invoque; aprobaciones descritas como beta por un tercero [no verificado]; costo por actividad |
| **Relevance AI** | Aprobar herramientas desde Slack con parametros visibles | "Tool approval from Slack": cada solicitud muestra herramienta y parametros, aprobar/rechazar de un clic, se activa en el trigger de Slack [oficial: relevanceai.com, 2026-01-19]; RBAC/SSO/auditoria en Enterprise | El post no dice si la aprobacion es por herramienta, por agente o por sesion ni quien puede aprobar [oficial: lectura propia] |
| **Lindy** | Disparadores variados, MCP bidireccional, browser tasks | Triggers email/calendario/webhook/schedule [terceros]; "confirm before sending"; changelog 2026-11-20: browser tasks y MCP hacia otras apps, aprobaciones siguen dentro de Lindy [oficial changelog] | Quejas de creditos y acciones equivocadas (analisis previo); un sitio sugiere cambios de plan gratis [terceros, contradice la pagina oficial] |
| **Gumloop** | Roles por agente y aprobaciones por Slack/email | Dos roles (owner/user; owner decide si el usuario puede ver instrucciones, conectores o crear triggers); aprobaciones por Slack o email; Model Router Auto; MCP alojado y tuneles privados; triggers de webhook para agentes [oficial changelog via busqueda; blog sin detalle de granularidad] | Pagina de HITL no detalla que acciones disparan pausa ni quien aprueba [oficial: lectura propia] |
| **Dust** | Espacios (Spaces) como frontera de datos y permisos | Spaces abiertos o restringidos; agentes solo alcanzan datos que permite la herramienta conectada; webhook sources solo admin, con secreto, eventos filtrados e ignorados visibles, triggers fallidos registrados [oficial: docs.dust.tt]; Pods compartidos (ago-2026) [no verificado] | HITL no documentado en lo encontrado; orientado a conocimiento, no a ejecutar acciones externas |
| **Glean Agents** | Permisos heredados: el agente corre con la identidad de quien lo dispara | Acciones de escritura pausan en la web app con panel de confirmacion (app destino y cambio); modo "solo borrador", area de staging, aprobacion para cierres de ticket o accesos; marco AWARE (5 pilares) [oficial: glean.com] | En agentes programados "el control pasa a gobernanza" (no hay humano en el momento) [oficial]; enterprise |
| **CrewAI AMP** | RBAC por entidad y trazas | Roles por automatizacion (run, traces, manage_settings, human_in_the_loop); trazas con razonamiento, llamadas y tokens; PII redaction por politica (solo Enterprise/Ultra); HITL gestionado solo para Flows, no Crews segun un tercero [terceros/oficial docs.crewai.com; verificar] | Precio opaco; es nuestro motor, no solo rival; el HITL gestionado no cubre Crews [terceros] |
| **n8n** | Aprobacion antes de ejecutar una herramienta concreta | Pausa del agente antes de la herramienta elegida; canales Slack, Telegram, Chat, Gmail/Outlook; el rechazo vuelve al modelo; desde v2.6 [oficial: docs.n8n.io] | Bugs reportados en 2.10.4: aprobar por Gmail/SMTP no devuelve el resultado al agente [terceros: foro n8n]; self-host y curva tecnica |
| **Manus** | Autonomia general con navegador/sandbox | Sandbox de ejecucion; guardrail con advertencia de seguridad [terceros] | Hijackeable por un email; el sandbox conservaba el token OAuth de Gmail; la aprobacion llego despues de ejecutar [terceros: darkreading, techradar]; creditos opacos (analisis previo) |
| **Viktor** | Compañero compartido en Slack/Teams con memoria de equipo | Memoria compartida entre personas; tareas recurrentes; "SOC 2" [oficial propio: viktor.com] | Sin aprobaciones, roles ni aislamiento descritos en su pagina; dependencia de Slack/Teams (riesgo de plataforma) [terceros]; cifras propias sin verificar |
| **Writer AI HQ / Beam AI** | Writer: ciclo de vida (aprobacion previa a produccion, supervision). Beam: HITL por riesgo y evals integrados | Writer Supervise (acceso temprano segun Sacra [terceros]); Beam: revision por confianza e impacto, presets de riesgo, evals como pruebas repetibles [oficial/terceros: beam.ai] | Afirmaciones de proveedor; sin fechas 2026 claras |
| **Sintra / Marblism** | (sin novedades 2026 encontradas) | ver analisis previo | ver analisis previo |

---

## 3. Funciones que el mercado ya trae y una PYME esperara (priorizadas)

| # | Funcion | Quien la tiene | Nota para nosotros |
|---|---|---|---|
| 1 | Aprobar el plan/acciones antes de enviar, publicar o pagar | Claude for Small Business, Copilot Studio, Relevance, n8n, Glean, Google, OpenAI (retirado), Gumloop | Ya es nuestro eje; ya no diferencia por si solo |
| 2 | Aprobar desde donde ya estas (Slack/Teams/email) con parametros visibles | Relevance (Slack), n8n (Slack/Telegram/Gmail), Copilot Studio (Teams), Gumloop (Slack/email) | Falta canal fuera de la oficina (backlog previo F5) |
| 3 | Permisos heredados del usuario / minimos por herramienta | Glean, Claude for SB, Zapier (restricciones de accion), Copilot Studio | Mostrar "que puede y que no puede hacer cada empleado" |
| 4 | Disparadores: schedule, webhook, email entrante, evento de app | Lindy, Zapier (email propio), Dust, Gumloop, Relevance, Google | Hoy tenemos schedule; webhook/email entrante serian el siguiente paso |
| 5 | Trazas legibles por tarea (razonamiento, herramienta, costo) | CrewAI AMP, Salesforce, Copilot Studio | Nuestra oficina + timeline es ventaja si se llega a este nivel de detalle |
| 6 | Evals/pruebas antes de publicar y monitoreo despues | Copilot Studio (GA), Salesforce (GA), Beam; OpenAI lo retira | Para PYME: "prueba mi empleado con 5 casos antes de darle permiso de enviar" |
| 7 | Deteccion de PII e inyeccion como paso del flujo | Zapier (todos los planes), Entra (red), Writer | Verificable y vendible; ojo con falsos negativos documentados |
| 8 | Conectores a contabilidad/pagos/CRM de PYME y MCP | Claude for SB (QuickBooks, PayPal, HubSpot, DocuSign), Zapier, Gumloop, Lindy | Priorizar conectores con facturacion local (analisis previo) |
| 9 | Memoria compartida de equipo | Viktor, Dust (Spaces), Gumloop (Company Brain) | Nuestra memoria por cliente es un matiz util |
| 10 | Kill switch / pausar agente | ServiceNow, Agent 365 | Facil de copiar y muy comunicable |

---

## 4. Huecos sin resolver bien (donde ganar), con evidencia

1. **Aprobar sin fatiga: granularidad y recordar decisiones por destinatario.** Evidencia: Copilot Studio es el unico con "aprobar sesion" y no esta en GA confirmado [terceros]; Relevance y Gumloop no documentan granularidad ni quien aprueba [oficial: lectura propia]; la fatiga de aprobacion se menciona solo como opinion, sin encuesta [terceros]. Jugada: aprobar "esta vez / esta sesion / siempre para este destinatario o dominio", con riesgo visible y revision periodica de reglas.
2. **Aprobar ANTES de que haya efecto, con aislamiento de credenciales.** Evidencia: en Manus la aprobacion llego despues de ejecutar el codigo y el sandbox tenia el token de Gmail [terceros]; el guardrail de Zapier es una herramienta que el modelo puede no invocar [terceros]. Jugada: puerta de aprobacion aplicada por el backend (el modelo no puede saltarsela) y credenciales fuera del alcance del modelo (ya en nuestra arquitectura); comunicarlo con una prueba concreta.
3. **Inyeccion de prompt desde contenido entrante (email, adjuntos, documentos).** Evidencia: un email secuestro a Manus [terceros]; no encontre ninguna encuesta de PYME sobre el tema [no verificado]. Jugada: tratar todo contenido externo como no confiable, mostrarlo marcado al aprobar, y que cualquier accion que nazca de contenido de un tercero exija aprobacion aunque la regla diga "automatico".
4. **Evals comprensibles para un dueno de PYME.** Evidencia: los evals GA son para makers y desarrolladores (Copilot Studio, Salesforce, Custom Scorers) [oficial]; OpenAI retiro su producto de evals [oficial]; Beam recomienda aflojar supervision solo con datos de evals [terceros]. Jugada: "prueba de empleado" con casos reales de su negocio y un historial de aprobados/rechazados/editados que sirva como senal de calidad y para ofrecer subir autonomia.
5. **Supervision de tareas de larga duracion y programadas.** Evidencia: Glean dice que en agentes programados el control pasa a gobernanza [oficial]; Google lo llama "no resuelto" [terceros]; Cowork programado exige la app abierta (analisis previo). Jugada: tareas programadas que se detienen en la puerta de aprobacion y la dejan en una bandeja con caducidad, sin ejecutar hasta que alguien responda.
6. **Plano de control para PYME, en espanol.** Evidencia: Agent 365, AI Control Tower, Agent Registry y Glean Protect son todos enterprise [terceros/oficial]; Claude for Small Business y Viktor no muestran inventario de agentes ni roles [terceros/oficial propio]. Jugada: inventario de empleados IA con permisos, ultima actividad, gasto y kill switch en una pantalla.
7. **Aprobacion con diff y evidencia, no solo "parametros".** Evidencia: Relevance muestra herramienta y parametros [oficial]; Glean, app destino y cambio [oficial]. Nadie documenta diff de borrador editable ni "por que lo hice" con fuentes. Jugada: tarjeta de aprobacion con borrador editable, fuentes y riesgo.
8. **Conflictos entre agentes y roles humanos (quien aprueba que).** Evidencia: CrewAI separa permisos HITL por rol [oficial docs]; Gumloop owner/user [terceros]; Dust solo admin crea webhooks [oficial]. Para PYME (2-30 personas) no vi un modelo simple "el contador aprueba lo de contabilidad, el dueno lo legal". Jugada: aprobador por departamento y suplente.
9. **Orquestacion multiagente visible.** Evidencia: ServiceNow Orchestrator y Agent Teams de Claude Code existen pero para IT/devs [terceros]; ninguno en esta revision muestra handoffs entre roles de negocio de forma legible a un no tecnico. Jugada: nuestro timeline de delegaciones en la oficina.

---

## 5. Implicaciones y limites

- Riesgo nuevo: Anthropic (Claude for Small Business) y Viktor compiten por "dueno de PYME + aprobar antes de actuar". Diferenciar por: espanol, equipo con roles persistentes, oficina visible, aprobacion con diff, aislamiento de credenciales, plano de control.
- Lo que NO encontre: detalle de la aprobacion en Viktor; GA de la aprobacion por herramienta de Copilot Studio; documentacion oficial leida de n8n/Dust/CrewAI (solo resumenes); novedades 2026 de Sintra, Marblism, Manus (aparte del incidente) y Cognition; trazas/observabilidad de Lindy y Relevance; como reciben email entrante Lindy y Relevance de forma nativa.
- Cifras de Viktor (workspaces, ronda) y de Agent 365 ($15/usuario) son de una sola fuente; no usarlas en material comercial.
- Salesforce: las observaciones de Dreamforce vienen de su propio blog [oficial] y reflejan anuncios, no resultados medidos.

---

## 6. Fuentes

Oficiales:
- OpenAI, nota de cierre de Agent Builder y Evals (2026-06-03; efectivo 2026-11-30): https://openai.com/index/introducing-agentkit/
- Salesforce, anuncios Dreamforce 2026: https://www.salesforce.com/blog/dreamforce-2026-announcements/
- Relevance AI, Slack tool approval: https://relevanceai.com/posts/2026-01-19-slack-tool-approvals-approve-or-reject-agent-tools
- Microsoft, Agent 365 GA: https://microsoft.com/en-us/security/blog/2026/05/01/microsoft-agent-365-now-generally-available-expands-capabilities-and-integrations
- Microsoft, Agent Evaluation GA: https://techcommunity.microsoft.com/blog/copilot-studio-blog/agent-evaluation-in-microsoft-copilot-studio-is-now-generally-available/4507392
- Microsoft, Entra Internet Access y proteccion de inyeccion: https://www.microsoft.com/en-us/security/blog/?p=145742
- Anthropic, Claude for Small Business: https://www.anthropic.com/news/claude-for-small-business (en resultados de busqueda; no la lei completa)
- Anthropic, Cowork para enterprise: https://claude.com/blog/cowork-for-enterprise
- Glean, gobernanza de agentes: https://www.glean.com/ai-agents/agent-governance y https://www.glean.com/blog/agentic-security-aware
- Dust, webhooks y permisos: https://docs.dust.tt/changelog/webhooks-as-triggers y https://docs.dust.tt/docs/access-controls-and-permissions
- n8n, HITL para herramientas: https://docs.n8n.io/advanced-ai/human-in-the-loop-tools
- CrewAI, RBAC y plano de control: https://docs.crewai.com/en/enterprise/features/rbac (variantes de version) y https://docs.crewai.com/v1.15.5/en/enterprise/features/agent-control-plane/overview.md
- Gumloop: https://gumloop.com/blog/human-in-the-loop y https://www.gumloop.com/changelog
- Lindy changelog: https://lindy.ai/changelog
- Google, Workflow Builder / Agent Designer: https://docs.cloud.google.com/gemini/enterprise/docs/agent-designer
- Viktor (autodescripcion): https://viktor.com/ai-coworker
- Beam, evals: https://beam.ai/agentic-insights/how-to-eval-ai-agents
- Zapier, AI Guardrails: https://help.zapier.com/hc/en-us/articles/43960366238221

Terceros:
- Copilot Studio, aprobacion de herramientas (roadmap RM570434): https://mc.merill.net/message/RM570434
- ServiceNow: https://theregister.com/2026/05/05/servicenow_clears_agents_for_landing/ ; https://www.scworld.com/brief/servicenow-expands-ai-control-tower-to-manage-enterprise-ai-assets ; https://www.techtarget.com/it-infrastructure/news/366623676/ServiceNow-expands-AI-governance-emphasizes-ROI
- Google: https://itbrief.com.au/story/google-expands-gemini-enterprise-with-governance-features ; https://www.computerworld.com/article/4161990/gemini-enterprise-update-brings-ai-agents-into-collaborative-workflows.html
- Zapier guardrails y gobernanza: https://www.businesswire.com/news/home/20260330262542/en/AI-Guardrails-by-Zapier-Gives-Teams-Inline-Safety-Checks-For-Every-AI-Powered-Workflow ; https://itbrief.com.au/story/zapier-expands-ai-governance-controls-for-enterprise-users
- Manus, incidente de inyeccion: https://darkreading.com/application-security/prompt-injection-bug-agentic-ai-app-manus ; https://techradar.com/pro/security/this-popular-ai-agent-could-be-hacked-by-a-single-email-with-potentially-disastrous-consequences ; https://codeant.ai/security-research/manus-prompt-injection-attack-desktop-takeover
- Claude for Small Business: https://www.axios.com/2026/05/13/anthropic-claude-small-business-smb ; https://www.theregister.com/ai-ml/2026/05/13/anthropic-butts-in-to-small-business-promises-help-with-payroll-and-other-core-tasks/5239967
- Cowork/Managed Agents: https://9to5mac.com/2026/04/09/anthropic-scales-up-with-enterprise-features-for-claude-cowork-and-managed-agents/
- Encuestas VB Pulse: https://venturebeat.com/vb-pulse-agentic-reliability-and-evals-report-september-2026 ; Upwork SMB: https://www.upwork.com/resources/state-of-ai-in-smbs
- Viktor: https://www.startuphub.ai/news/viktor-the-ai-coworker-living-in-slack
- n8n bug: https://community.n8n.io/t/hitl-on-latest-2-10-4/274050
- Writer / Sacra: https://sacra.com/chat/h/c587a7a5-0904-4d9b-940e-40dd0b29af76/

[no verificado]: cifras de Viktor y precio de Agent 365; HITL y evals de n8n, Dust, Relevance en detalle; fechas de GA de Agent Designer y de la aprobacion de herramientas de Copilot Studio; estado actual de Sintra, Marblism, Cognition.

---

## 6. Lo implementado tras esta revision (2026-11-30)

| Funcion | Copiada / mejorada de | Como la hacemos mejor | Commit |
|---|---|---|---|
| Datos personales o bancarios en lo que sale exigen aprobacion | Zapier (guardrail PII), Writer | Obligatorio en el gateway, no una herramienta que el modelo puede saltarse; IBAN y DNI/NIE validados (sin falsas alarmas) | b44999a |
| Disparadores de entrada: "cuando llegue algo, el equipo trabaja" | Lindy, Zapier, Dust, Gumloop | El pedido nace marcado como contenido de terceros: toda accion con efectos pide aprobacion aunque el agente sea autonomo (el caso Manus); tope por hora, deduplicado, freno de emergencia, auditoria | merge d416df2 |
| Plano de control en Agentes: autonomia, ultima actividad, gasto del mes, pausa y estado del freno | ServiceNow AI Control Tower, Agent 365, Glean Protect | En una sola pantalla y en espanol, para PYME | f2bff15 |
| Aprobar "solo esta vez / esta sesion (8 h) / este proyecto / siempre para este agente" | Copilot Studio (aprobar sesion) | Solo para acciones internas y reversibles; los envios externos siempre piden aprobacion | f2bff15 |
| Reintentar una tarea fallada o caducada desde "Te necesitan" | (higiene basica) | Un clic, mismo pedido, con las tareas que esperaban | 209b914, 304d787 |
| El informe dice que no se hizo; nada de jerga interna en lo que ve el cliente | — | Hallado en QA en produccion | b56f37e |
| Sesion estable con varias pestanas (margen de reutilizacion del token) | Auth0/Okta (reuse interval) | — | 7d1e7e8 |
| Conectores MCP (HubSpot, Stripe, Notion...) | Claude for SB, Zapier, Gumloop | Lectura solo de herramientas marcadas por el admin; toda accion con aprobacion y tarjeta legible; clave fuera del modelo; sin IPs privadas | merge 4936756 |
| Tarjeta de aprobacion con historial ("ya aprobaste 4 envios a esta direccion" / "primera vez") y diferencias del borrador editado | Copilot Studio, Relevance (parametros) | Evidencia, no solo parametros; probado en Postgres real | merge 2802cb7 |
| Aprobador suplente ("mientras no estoy, aprueba X") | CrewAI, HITL enterprise | Respeta oficina, rol minimo y doble aprobacion (dos humanos distintos); se apaga solo | merge d80a125 |
| Un agente nunca pregunta dos veces lo mismo | (fallo hallado en QA) | La respuesta anterior vuelve reforzada; si insiste, falla con motivo claro | a45c3fe |
| Planes del tamano del pedido; tarjetas de archivos y conexiones en texto humano | (fallo hallado en QA) | Minimo de tareas, nada no pedido, maximo 5 | 65a9bb0 |
| El navegador ya no rellena tu contrasena en claves de conexiones | (fallo hallado en QA) | Prueba que vigila todos los campos | 7ac875f |

Decision deliberada: **no** se permite "aprobar siempre los envios a este destinatario". Todo envio externo sigue pidiendo
una persona; es el suelo de seguridad que nos separa de los incidentes tipo Manus. Para reducir la fatiga se usan la
aprobacion por sesion (acciones internas) y la aprobacion desde el correo/Slack/Teams con enlace firmado de un solo uso
(ya existente).

Pendientes: "prueba de empleado" (evals para PYME, en curso), correo propio de cada agente, agente que navega la web
en entorno aislado, Ensenale una vez, Voz, galeria de flujos de un clic, plantillas MCP para QuickBooks/Holded/HubSpot,
re-descubrir herramientas de una conexion MCP existente, casos de QA 10-50.
