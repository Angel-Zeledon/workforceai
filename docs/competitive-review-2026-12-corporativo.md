# Revisión competitiva 2026-12: producto para corporativos con departamentos

Fecha: 2026-12-07. Sustituye, para el nuevo público (solo corporativos, ver `CLAUDE.md`), a `competitive-review-2026-11.md`, que se hizo pensando en PYME.

Convenciones: [oficial] = página del proveedor (leída entera con WebFetch, o resultado de búsqueda que cita su página); [terceros] = prensa, blogs, analistas; [no verificado] = no pude confirmarlo. Límites honestos: la búsqueda devuelve resúmenes, no páginas; solo leí completas dos (Glean Insights de agentes y la descripción general de Agent 365). Los precios de Enterprise de OpenAI y Anthropic no son públicos: lo que aparece son estimaciones de terceros. No se probó ningún producto. Del lado nuestro, «la tenemos» significa que encontré código o textos de pantalla (rutas citadas); «no encontrado» significa que busqué y no apareció, no que sea imposible que exista.

---

## 1. Resumen

1. **La gobernanza de agentes ya es una categoría de pago aparte.** Microsoft Agent 365 (GA 2026-05-01; registro de agentes con dueño, uso y riesgo; revisión y aprobación antes de publicar; bloqueo inmediato; costos por usuario, grupo y agente con topes) [oficial: learn.microsoft.com]; ServiceNow AI Control Tower con interruptor de parada [terceros]; Glean con políticas por grupo y agentes con identidad propia [oficial]. Nuestro «Detener todo», la pausa por agente, la escalera de confianza y el historial versionado de agentes están a la altura de lo que describen, y varias piezas (alertas de actividad inusual, topes de gasto) no las vi en los demás con ese detalle.
2. **El empleado entra por un chat con un catálogo de agentes que su empresa aprobó.** ChatGPT (pestaña Agentes con los agentes que comparte el equipo) y Microsoft (Agent Store con aprobación del administrador) lo hacen así. Tenemos el chat `/asistente` y el selector de agentes, pero no encontré un catálogo interno con flujo «proponer, aprobar, publicar» (ver 3, filas 1 y 2).
3. **La analítica de adopción se filtra por departamento y por jefe.** Glean: usuarios activos, ejecuciones por resultado, uso por departamento, filtros de departamento y de jefe, votos de utilidad [oficial]. OpenAI: exportación por función con tablas de usuarios y agentes, 120 días de historial [oficial, vía resumen]. Ya la estamos construyendo; el punto que nos falta es el voto de utilidad por respuesta.
4. **El cumplimiento llegó a los chats de IA.** Google Vault admite reglas de conservación y retención legal («litigation holds») para la app Gemini desde junio de 2026 [oficial]; Microsoft Purview cubre auditoría, retención y eDiscovery de las interacciones con Copilot, pero NO aplica retención ni retención legal a los elementos de memoria de Copilot [oficial, vía resumen]; OpenAI y Anthropic ofrecen una API de cumplimiento (conversaciones, archivos, configuración de agentes, memorias) [oficial]. Nuestra retención por empresa con pisos mínimos ya existe; la retención legal está en construcción. Si la cubrimos también sobre la memoria, superamos a Microsoft en ese punto.
5. **Los precios por asiento se aplanan en 20-30 USD, y la IA con agentes se cobra aparte por uso.** ChatGPT Business 20 USD (anual), Claude Enterprise ~20 USD más consumo a tarifa de API [terceros], Gemini Enterprise 21-30 USD, Copilot con Agent 365 a 15 USD extra y E7 a 99 USD, Salesforce de 195 a 550 USD por usuario con créditos de consumo. El asiento es barato; el consumo y la gobernanza son lo que se negocia.
6. **Quien más se parece a nuestra estructura (un departamento = un espacio con sus agentes, archivos y reglas) es Dust** (espacios abiertos y restringidos, grupos sincronizados por SCIM, agentes que heredan el acceso de los espacios) [oficial, vía resumen]. No tiene oficina en 3D ni escalera de confianza que yo haya visto.
7. **Lo que nadie combina** (por lo que encontré): capacitación con certificación por rol, oficina visual por departamento, aprobaciones con reglas por monto y doble aprobación, y todo en español. Es una ventaja de producto para vender, no una garantía: no revisé a todos los competidores en español.

---

## 2. Competidores

| Competidor | Qué es hoy para un corporativo | Precio por asiento (fuente) | Lo que más nos importa |
|---|---|---|---|
| ChatGPT Business / Enterprise (OpenAI) | Espacio de trabajo con proyectos, agentes de espacio de trabajo (sucesores de los GPTs), plugins con mercado administrado, memoria con alcance por proyecto | Business 20 USD/mes anual, 25 mensual; Premium 100/125; máx. 200 asientos por suscripción desde 2026-08-24 [oficial]. Enterprise sin precio público; estimaciones ~60 USD, mínimo ~150 asientos [terceros] | Consola global con claves de administrador, grupos, gestor de grupo con tareas delegadas (analítica, límites de uso), SCIM, API de cumplimiento, controles de gasto, memoria desactivable por el administrador |
| Claude Enterprise (Anthropic) | Chat, proyectos, Cowork, Claude Code; MCP | ~20 USD/mes anual + uso a tarifa de API; Team 20/100 USD [terceros: tldv, activepieces; no leí claude.com/pricing] | Registros de auditoría, API de cumplimiento, API de analítica, OpenTelemetry, centro de seguridad con informe descargable, organización padre con consola propia (beta), cierre remoto de sesión (beta), lista de IP permitidas [oficial] |
| Microsoft 365 Copilot + Copilot Studio + Agent 365 | Copilot en las apps de oficina, tienda de agentes con aprobación, registro y control de agentes | Agent 365: 15 USD/usuario/mes; incluido en M365 E7 a 99 USD [terceros: rencore, techtarget; licencias [oficial] en microsoft.com/licensing/faqs/122, no leído completo]. Copilot Studio: Copilot Credits | Registro con dueño, uso y riesgo; solicitudes de agentes que el administrador aprueba; plantillas de agentes; costo por usuario, grupo y agente con topes; Purview para auditoría y eDiscovery [oficial] |
| Google Gemini Enterprise | Chat, galería de agentes, Agent Designer | Business 21 USD, Standard/Plus 30 USD [oficial vía resumen; TechCrunch coincide]; un tramo de 60 USD no confirmado | Galería de agentes con estados activo, suspendido y deshabilitado; observabilidad por agente (desde 2026-06-17); retención del historial; Vault con retención legal para la app Gemini [oficial] |
| Glean | Búsqueda y agentes sobre los sistemas de la empresa | Sin precio público [no verificado] | Permisos comprobados en cada petición; compartir agentes por persona, departamento o empresa; políticas por grupo que se prueban antes de desplegar; tablero de agentes con filtro por departamento y jefe [oficial] |
| Dust | Espacios por departamento con agentes sobre sus datos | Pro 30 USD (24 anual), Max 150 USD, Enterprise a medida con mínimo ~100 usuarios [terceros: activepieces, withorb] | Espacios abiertos y restringidos (hasta 100 en Enterprise), grupos por SCIM, claves de API acotadas a espacios [oficial vía resumen] |
| Writer AI HQ | Plataforma de agentes; la Biblioteca de agentes se retira el 2026-09-30 y pasa a Playbooks | Sin precio público [no verificado] | Biblioteca de playbooks por equipo, perfiles de conector, observabilidad, claves de cifrado propias [oficial vía resumen] |
| Salesforce Agentforce | Agentes sobre CRM; estructura por ediciones | Core 195, Advanced 395, Max 550 USD/usuario/mes; complemento «Coworker» 50 USD; créditos Flex 500 USD por 100 mil [oficial, páginas de Salesforce por región] | Los agentes largos piden confirmación según reglas; monitoreo de salud de agentes [terceros/oficial, de la revisión anterior] |
| Moveworks / ServiceNow | EmployeeWorks (frente de IA para empleados) y AI Control Tower (descubrir, gobernar, costos, interruptor de parada) | Sin precio público [no verificado] | Control Tower: todo lo que hace un agente pasa por identidad, permisos y auditoría; GA esperada en agosto de 2026 [terceros] |

---

## 3. Función, quién la tiene y si la tenemos

«En construcción» = ya encargada, no se propone como nueva (se indica si la competencia lo hace mejor).

| # | Función | Quién la tiene | ¿La tenemos? | Nota |
|---|---|---|---|---|
| 1 | Catálogo interno de agentes que el empleado explora y usa | ChatGPT (pestaña Agentes), Microsoft (Agent Store), Google (galería), Glean | Parcial | Tenemos la galería de equipos listos para contratar (`TeamsGallery`) y el selector del chat, pero eso es del administrador, no un catálogo publicado por la empresa para empleados |
| 2 | Flujo de solicitud y aprobación para publicar un agente | Microsoft (Agentes > Solicitudes), ChatGPT (permisos de uso, creación y compartición) | No encontrado | Hay aprobaciones de acciones, no de publicación de agentes |
| 3 | Registro de agentes con dueño, uso, riesgo y agentes huérfanos | Microsoft Agent 365, ServiceNow, Glean | Parcial | `ControlPlane.tsx` y `agenthistory` dan lista y versiones; no vi dueño obligatorio ni reasignación |
| 4 | Panel de dirección por departamento | Glean, Microsoft, ChatGPT | En construcción | Ellos filtran también por jefe |
| 5 | Presupuesto por departamento | Microsoft (topes por grupo y usuario), ChatGPT (límites por grupo) | En construcción | Ya existen topes de gasto y reporte por departamento (`governance/reports.go`); la competencia añade límite por persona y aviso al acercarse |
| 6 | Reglas de aprobación editables por la empresa | Glean (políticas por grupo con prueba previa), Microsoft (plantillas de políticas) | En construcción | La nuestra es por monto, tramos, doble aprobación y destinatario nuevo, más fina para dinero; falta probar contra casos antes de aplicar |
| 7 | Permisos delegables a líderes | ChatGPT (gestor de grupo), Glean (moderador de analítica) | En construcción | ChatGPT delega analítica, límites de uso y permisos de funciones por grupo |
| 8 | MCP propio por empresa con herramientas por agente | ChatGPT (plugins y mercados administrables), Microsoft (herramientas permitidas), Claude | En construcción | Ya hay API e MCP interno (`api/mcp_api_test.go`) |
| 9 | Memoria visible y gobernable | ChatGPT (memoria por proyecto, el administrador la activa o no), Microsoft (memoria sin retención) | En construcción | Ellos no dejan al empleado ver y borrar a nivel de agente de forma clara en lo que leí [no verificado] |
| 10 | Biblioteca de pedidos por departamento | Writer (biblioteca de playbooks por equipo), ChatGPT (agentes compartidos) | En construcción | Writer lo llama gobernanza de automatizaciones, no biblioteca de pedidos |
| 11 | Analítica de adopción por departamento | Glean, ChatGPT, Claude (API de analítica), Microsoft | En construcción | Glean: ejecuciones por resultado, votos, filtro por jefe; Claude: API |
| 12 | Retención de datos por empresa | ChatGPT, Google (Vault), Microsoft (Purview) | Sí | `governance/retention.go`, pisos de 30, 30 y 365 días y purga por lotes (`AdminRetention.tsx`) |
| 13 | Retención legal y eDiscovery | Google (Vault), Microsoft (Purview) | En construcción | Purview no cubre la memoria: hacerlo nos pone por delante |
| 14 | Exportación para cumplimiento | OpenAI y Anthropic (API de cumplimiento), Microsoft | En construcción | Ya exportamos la auditoría en CSV, JSON y ZIP (`governance/auditexport.go`) |
| 15 | Instrucciones de empresa y de departamento para todos los agentes | Dust (acceso por espacios), ChatGPT (instrucciones de proyecto) [no verificado] | En construcción | No encontré en los competidores instrucciones a nivel de departamento que se hereden |
| 16 | Capacitación con certificaciones | Writer (guía de formación), Microsoft (guías de adopción) | En construcción | Rutas, exámenes y certificados con verificación pública (`/capacitacion`); en competidores solo vi guías, no certificado verificable |
| 17 | Interruptor de parada general y pausa por agente | ServiceNow, Microsoft (bloqueo inmediato), Google (suspender) | Sí | `controls/controls.go`, `KillSwitchDialog.tsx`, niveles y modo de solo lectura |
| 18 | Alertas de actividad inusual | Microsoft Defender, ServiceNow | Sí | `controls/anomaly.go`, con reglas explicables y congelamiento opcional |
| 19 | Auditoría con exportación | Todos | Sí | `audit/` con cadena de integridad y exportación |
| 20 | SSO y SCIM | Todos | Sí | `sso/`, `scim/`; la carpeta de SCIM menciona grupos, no comprobé si se mapean a departamentos |
| 21 | Informe de uso y costos por agente, persona, proyecto, departamento | Microsoft, ChatGPT | Sí | `governance/reports.go`, cuatro dimensiones |
| 22 | Control de privacidad con detección de datos personales | Microsoft Purview | Parcial | `sanitize/pii.go` detecta IBAN, DNI y RFC y obliga a una persona a revisar antes de salir; no es un motor de prevención de pérdida de datos general |
| 23 | Historial de versiones del agente con restauración | Microsoft, Google (por agente) | Sí | `agenthistory/` (versiones y restore) |
| 24 | Casos de oro y puntuación de calidad por agente | Microsoft (Agent Evaluation), Salesforce | Sí | `quality/` y `GoldenCases.tsx`; no está atado a la publicación del agente |
| 25 | Voto de utilidad por respuesta (pulgar) | Glean (votos agregados), ChatGPT | No encontrado | Sin coincidencias en `components/chat` |
| 26 | Tareas recurrentes pedidas desde el chat | ChatGPT (tareas), Copilot | No encontrado | Hay rituales y «mientras no estabas»; no encontré una programación libre del empleado |
| 27 | Lista de IP permitidas y cierre remoto de sesión de un miembro | Claude Enterprise | Parcial | Cada persona cierra sus sesiones (`mfa.logoutAll`); no vi que el administrador cierre las de otro ni limite IP de acceso |
| 28 | Informe descargable de postura de seguridad | Claude (centro de seguridad) | No encontrado | Tenemos `SecurityCenter.tsx` en pantalla, sin informe para auditores |
| 29 | Claves de cifrado propias y residencia de datos | Writer (BYOK), Google (límites soberanos) | No encontrado | Hay bóveda de secretos (`vault/`), no claves del cliente |
| 30 | Modelos permitidos por grupo | ChatGPT (permisos por funciones y modelos por grupo) | Parcial | `ModelProviderSettings.tsx` es de la empresa, no por departamento |
| 31 | Espacios por departamento con aislamiento | Dust, Glean | Sí | Oficinas privadas con sello (D3), p. ej. `goals`, `rituals`, `away` aplican el sello |
| 32 | Ausencias y cobertura de aprobaciones | No lo vi en los competidores | Sí | `absences/` |
| 33 | Ofic. visual en 3D por departamento | Nadie | Sí | Diferenciador |

---

## 4. Top 15 priorizado (nuevo, para un corporativo con departamentos)

Criterio: lo que el comprador (TI, cumplimiento, dirección) pregunta en una compra y lo que el líder y el empleado notan a diario; esfuerzo estimado a ojo.

1. **Catálogo de agentes de la empresa con solicitud, revisión y publicación** (empleado pide, líder aprueba para su departamento, dirección para toda la empresa). Lo tienen Microsoft, ChatGPT y Google. Esfuerzo: medio.
2. **Puerta de calidad antes de publicar**: un agente solo entra al catálogo si pasa sus casos de oro. Microsoft y Salesforce lo ponen en su ciclo. Reutiliza `quality/`. Esfuerzo: bajo.
3. **Dueño obligatorio por agente y aviso de agentes sin dueño** con reasignación (Agent 365). Esfuerzo: bajo.
4. **Pulgar de utilidad por respuesta**, agregado por agente y departamento (Glean). Alimenta la analítica de adopción en construcción. Esfuerzo: bajo.
5. **Tareas recurrentes desde el chat del empleado** («cada lunes resúmeme…»), con aprobación como el resto (ChatGPT). Esfuerzo: medio.
6. **Límite por persona y aviso al acercarse al tope**, con solicitud de más cupo al líder (Microsoft, ChatGPT). Complementa el presupuesto por departamento. Esfuerzo: bajo.
7. **Cierre remoto de sesión por el administrador y lista de IP permitidas** (Claude Enterprise). Lo pide cualquier cuestionario de seguridad. Esfuerzo: medio.
8. **Informe de postura de seguridad descargable para auditores** (Claude). Se arma con lo que ya muestra `SecurityCenter.tsx`. Esfuerzo: bajo.
9. **Probar una política contra casos reales antes de aplicarla a toda la empresa** (Glean). Ampliar la vista previa de reglas de aprobación. Esfuerzo: medio.
10. **Modelos permitidos por departamento** (ChatGPT). Útil para Legal o RR. HH. con reglas de datos distintas. Esfuerzo: medio.
11. **Mapeo automático de grupos SCIM a departamentos y roles** (Dust); verificar primero qué hace hoy `scim/`. Esfuerzo: bajo a medio.
12. **Salud de agentes en producción**: ejecuciones por resultado (bien, fallida, pausada) por agente y por departamento (Glean, Salesforce). Esfuerzo: bajo, con datos que ya se guardan.
13. **Claves de cifrado propias y elección de región** (Writer, Google). Es un freno de compra en banca y salud; lo dejo medio-bajo en prioridad porque cuesta mucho. Esfuerzo: alto.
14. **Revisión periódica de accesos por el líder** (quién sigue en el departamento, qué agentes tienen acceso): común en gobierno de identidad [no verificado en estos competidores]. Esfuerzo: medio.
15. **Detección de datos sensibles más amplia (tarjetas, cuentas, historiales) con avisos de uso y bloqueo antes de enviar** (Purview). Ampliar `sanitize/pii.go`. Esfuerzo: medio.

### Los 3 primeros que copiaría

1. **Catálogo con solicitud y aprobación (1) con puerta de calidad (2).** Es lo que convierte nuestros agentes en algo que el empleado descubre y el líder aprueba; ChatGPT, Microsoft y Google ya lo tienen y la pregunta llegará en la primera demostración. La mitad del trabajo ya está hecha (casos de oro, permisos, oficinas).
2. **Pulgar de utilidad (4).** Esfuerzo bajo y cierra el hueco más visible frente a Glean: sin votos, la analítica de adopción en construcción cuenta usos pero no dice si sirvieron.
3. **Dueño obligatorio por agente (3).** Esfuerzo bajo y da respuesta directa a gobernanza («¿quién responde por este agente?»), el argumento central de Agent 365, sin construir un registro entero.

---

## 5. Fuentes (consultadas 2026-12-07; ver límites arriba)

- ChatGPT Enterprise, administración y notas de versión [oficial]: https://help.openai.com/en/articles/10128477-chatgpt-business-release-notes y https://openai.com/index/new-tools-for-chatgpt-enterprise
- Agentes de espacio de trabajo en ChatGPT [oficial]: https://openai.com/index/introducing-workspace-agents-in-chatgpt/ ; cobertura [terceros]: https://venturebeat.com/orchestration/openai-unveils-workspace-agents-a-successor-to-custom-gpts-for-enterprises-that-can-plug-directly-into-slack-salesforce-and-more
- Precios ChatGPT Business [oficial]: https://help.openai.com/en/articles/8792828-chatgpt-business-overview ; estimación Enterprise [terceros]: https://www.cloudzero.com/blog/chatgpt-enterprise-pricing/ y https://composio.dev/blog/chatgpt-enterprise-pricing
- Claude Enterprise, seguridad y cumplimiento [oficial]: https://claude.com/blog/claude-enterprise-security-updates y https://claude.com/enterprise ; precios [terceros]: https://tldv.io/blog/claude-enterprise-pricing/ y https://www.activepieces.com/blog/claude-enterprise-pricing-plans-seats-costs-2026.md
- Microsoft Agent 365, descripción general [oficial, leída]: https://learn.microsoft.com/microsoft-agent-365/overview ; solicitudes de agentes [oficial]: https://learn.microsoft.com/microsoft-agent-365/admin/agent-requests ; Agent Store [oficial]: https://learn.microsoft.com/microsoft-365/copilot/copilot-agent-store
- Precios Agent 365 y E7 [terceros]: https://rencore.com/en/blog/understanding-microsoft-agent-365-pricing y https://www.techtarget.com/searchitoperations/news/366639980/Microsoft-365-E7-adds-AI-governance-prices-draw-critiques ; licencias [oficial, no leído completo]: https://www.microsoft.com/licensing/faqs/122
- Purview y Copilot (retención, auditoría, eDiscovery) [oficial]: https://learn.microsoft.com/purview/retention-policies-copilot y https://learn.microsoft.com/en-us/purview/ai-m365-copilot ; [terceros] https://techcommunity.microsoft.com/blog/healthcareandlifesciencesblog/copilot-retention-auditing-and-ediscovery-a-deep-dive/4464910
- Google Gemini Enterprise [oficial]: https://cloud.google.com/gemini-enterprise y https://docs.cloud.google.com/gemini/enterprise/docs/release-notes ; Vault y Gemini [oficial]: https://workspaceupdates.googleblog.com/2026/06/google-vault-now-supports-retention-rules-and-litigation-holds-for-Gemini-app.html ; análisis [terceros]: https://futurumgroup.com/insights/can-google-gemini-enterprise-unlock-the-front-door-for-business-ai/
- Glean, tablero de agentes [oficial, leída]: https://docs.glean.com/administration/insights/agents ; gobierno de agentes [oficial]: https://www.glean.com/ai-agents/agent-governance y https://www.businesswire.com/news/home/20260512379174/en/
- Dust, control de acceso [oficial]: https://docs.dust.tt/docs/access-controls-and-permissions y https://docs.dust.tt/docs/user-documentation/admins/admin-governance/workspace-governance-roles-groups-and-permissions ; precios [terceros]: https://www.activepieces.com/blog/dust-pricing-pro-and-max-plan-costs-for-2026 y https://www.withorb.com/pricing-atlas/dust
- Writer AI HQ [oficial]: https://writer.com/ai-hq y https://support.writer.com/articles/8335689949-migrating-no-code-agents ; [terceros] https://sacra.com/chat/h/c587a7a5-0904-4d9b-940e-40dd0b29af76/
- Salesforce Agentforce, precios [oficial]: https://www.salesforce.com/agentforce/pricing/ y https://www.salesforce.com/in/news/stories/salesforce-simplifies-editions-2026/ ; consumo [terceros]: https://futurumgroup.com/?p=99613
- ServiceNow y Moveworks [terceros]: https://theregister.com/2026/05/05/servicenow_clears_agents_for_landing/ , https://www.constellationr.com/insights/news/servicenow-integrates-moveworks-launches-autonomous-workforce-employeeworks y https://www.reworked.co/digital-workplace/servicenow-launches-action-fabric-major-overhaul-of-ai-control-tower/

Código nuestro mirado: `backend/internal/{governance,controls,audit,agenthistory,quality,trust,sanitize,scim,sso,absences,academy,policy,vault}`, `frontend/src/components/{admin,security,settings,agents,chat,teams,learn}`, `frontend/src/lib/i18n/es.json`.
