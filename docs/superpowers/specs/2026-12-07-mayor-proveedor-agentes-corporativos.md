# Ser el mayor proveedor de agentes para corporativos grandes: cómo lo hacen los líderes y qué nos falta

Fecha: 2026-12-07. Tipo: investigación y análisis de brechas, sin cambios de código. Construye sobre `docs/competitive-review-2026-12-corporativo.md` y `docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md` (no repite sus tablas) y sobre la meta nueva de `CLAUDE.md`: todos los agentes de un corporativo grande, creados aquí o en otras plataformas, pasan por nosotros.

## Cómo leer este documento

- **Fuentes**: cada fila trae enlace y fecha. Casi todo es página del propio proveedor o prensa que la cita [proveedor]; las de analistas son resúmenes públicos [analista]. Solo vi resúmenes de búsqueda, no leí cada página completa; lo que sale de una sola fuente de proveedor es una afirmación de venta, no una medición. Donde no pude confirmar algo lo digo.
- **Nuestra calificación**: `tenemos` = existe y se puede usar de punta a punta; `a medias` = hay piezas pero falta algo que se dice; `no tenemos` = busqué en el código y no apareció. Nuestro código lo revisé con búsquedas dirigidas: «no tenemos» significa «no lo encontré», no que sea imposible que exista.
- **Excluido** (ya hecho o en camino, según `CLAUDE.md` y la memoria del 2026-12-07): panel de dirección, adopción, presupuestos por departamento, reglas de aprobación, delegación a líderes, MCP propio por herramienta con OAuth y conector de red interna, biblioteca de pedidos, memoria personal, cupo por persona, pulgares, reglas de la casa, responsable del agente, catálogo de agentes, retención legal y exportación, academia, modelo especialidad/puesto/agente, límites por puesto, altas masivas y clonado, baja y recontratación, mesa de ayuda, pedidos entre departamentos, paquetes por departamento.

---

## (a) Cómo lo hacen los líderes

### Lo más importante en una frase

En 2026 el mercado dejó de vender «un constructor de agentes» y pasó a vender **un registro y un centro de control de TODOS los agentes de la empresa, vengan de donde vengan**. Gartner ya tiene una categoría para esto, «plataformas de gestión de agentes de IA» (centralizan seguridad, gobierno y control de costos de agentes propios y comprados, sin depender de dónde se ejecutan), y publicó su Cuadrante Mágico el 2026-10-27 con Microsoft, IBM, Salesforce, ServiceNow y otros [analista, resumen: https://www.gartner.com/doc/8557473 y https://www.gartner.com/doc/8563673]. Gartner también publicó en 2026-02-25 su primera guía de mercado de «agentes guardianes» y recomienda que esa vigilancia sea **neutral, que sirva en varias nubes y plataformas**, porque la vigilancia incluida en cada plataforma solo gobierna su propio entorno [analista, resumen: https://thehackernews.com/2026/03/5-learnings-from-first-ever-gartner.html]. Esa neutralidad es exactamente el hueco que queremos ocupar.

### 1. Registro de agentes, identidad y «un solo lugar para gobernar»

| Proveedor | Qué hace (resumen) | Fuente y fecha |
|---|---|---|
| Microsoft | Agent 365 es el inventario completo, incluso de agentes sin identidad propia; Entra Agent ID da identidad a cada agente, con **patrocinador** (persona responsable) y flujos que traspasan el patrocinio cuando esa persona cambia de rol o se va; revisiones periódicas de acceso y atestación del dueño para agentes de alto impacto. Dicen apoyar A2A y MCP; no encontré cómo se aplican las revisiones a agentes de terceros. | https://learn.microsoft.com/entra/agent-id/agent-registry-convergence ; https://learn.microsoft.com/en-us/entra/agent-id/whats-new-agent-id ; https://learn.microsoft.com/en-my/Azure/foundry/agents/concepts/agent-365-integration [proveedor, consultado 2026-12-07] |
| ServiceNow | AI Control Tower descubre modelos, agentes, instrucciones y datos **en toda la empresa, no solo en ServiceNow**; gobierna también agentes de Microsoft (Copilot Studio, Foundry); una pasarela de IA aplica reglas en tiempo real a terceros (demo: un agente ajeno solo puede reembolsar menos de 25 USD y uno de 40 se bloquea). No pude confirmar si los terceros se dan de alta por API o a mano. | https://theregister.com/2026/05/05/servicenow_clears_agents_for_landing/ (2026-05-05); https://siliconangle.com/2026/10/15/servicenow-adds-ai-agent-controls-and-employee-automation-tools/ (2026-10-15) [prensa] |
| Google | Agent Registry (disponible en general según Google, 2026-07-29) es el catálogo único de agentes A2A, puntos de acceso y servidores MCP; cada agente tiene identidad propia (SPIFFE); por defecto toda conexión está bloqueada hasta que una política la permite; la galería de Gemini Enterprise tiene estados activo, suspendido y deshabilitado. Exige tarjeta de agente A2A 0.3.0. | https://docs.cloud.google.com/gemini/enterprise/docs/import-govern-agent-registry ; https://docs.cloud.google.com/gemini/enterprise/docs/agents-overview [proveedor] |
| AWS | Bedrock AgentCore: Identity, Gateway, Observability y Policy (Policy disponible en general 2026-03-03; guardrails dentro de las políticas 2026-06-17). Un Agent Registry con disponibilidad prevista el 2026-08-06 (no lo confirmé). | https://aws.amazon.com/about-aws/whats-new/2026/03/policy-amazon-bedrock-agentcore-generally-available ; https://aws.amazon.com/about-aws/whats-new/2026/06/amazon-bedrock-agentcore-policy-guardrails-generally-available [proveedor] |
| IBM | watsonx Orchestrate: catálogo gobernado con versiones semánticas y dependencias; pasarela de IA que descubre agentes de terceros (Bedrock, Microsoft, Google) y servidores MCP; se conecta a Entra e IBM Verify para identidades de agentes. No está claro qué es ya disponible y qué solo anunciado. | https://www.ibm.com/new/announcements/ibm-watsonx-orchestrate-advances-enterprise-ai-agent-management-with-new-capabilities-at-techxchange-2026 [proveedor, 2026] |
| Workday | **Agent System of Record**: fuente única de verdad de todos los agentes (de Workday, del cliente o de socios): registrar, configurar, activar, desactivar; socios se conectan por una pasarela con MCP y A2A; más de 65 socios; mercado de agentes. Marcan «medidos como inversiones, gobernados como empleados». | https://blog.workday.com/en-us/managing-ai-powered-future-of-work.html ; https://newsroom.workday.com/2025-06-03-Workday-Announces-New-AI-Agent-Partner-Network-and-Agent-Gateway-to-Power-the-Next-Generation-of-Human-and-Digital-Workforces [proveedor, 2025-06-03 y posterior] |
| UiPath | Maestro orquesta robots, agentes de terceros (Foundry, Bedrock, LangChain, CrewAI) y personas; catálogo con versión, pausa y retroceso; aprobación «quien hace / quien revisa» antes de publicar; los agentes se despliegan en carpetas que heredan permisos. | https://www.uipath.com/platform/agentic-automation ; https://www.uipath.com/blog/product-and-updates/orchestrating-the-agentic-enterprise-whats-new-in-uipath-2025-10 [proveedor, 2025-10] |
| Kore.ai | Agent Management Platform (2026-03-17) como centro de mando de agentes de toda la empresa: rendimiento, costos, políticas, deriva; gobierno y observabilidad antes de que un agente salga a producción (Artemis, 2026-05-22). | https://www.kore.ai/news/kore-ai-launches-agent-management-platform ; https://www.helpnetsecurity.com/2026/05/22/kore-ai-unveils-ai-native-platform-for-enterprise-multiagent-systems/ [proveedor y prensa] |
| Okta (recién llegado en agentes) | Agent SSO (disponible 2026-08-24, incluido en el SSO base) registra agentes como identidades de primera clase junto a las personas; «Okta for AI Agents» (de pago) descubre agentes en la sombra y les asigna dueño humano. Okta empuja el estándar «Cross App Access» como extensión de MCP. | https://okta.com/newsroom/press-releases/okta-brings-first-class-identity-to-ai-agents-with-agent-sso/ ; https://www.okta.com/newsroom/press-releases/ai-innovations-oktane-2026/ [proveedor, 2026] |

**Lo que se repite en todos**: (1) un registro único con dueño responsable, estado (activo, suspendido) y origen; (2) acepta agentes ajenos por **A2A y MCP** (tarjeta de agente); (3) identidad propia por agente, con vida limitada y revisión; (4) política que se aplica **en tiempo real a lo que el agente hace**, no solo a lo que se configuró; (5) descubrimiento de agentes «en la sombra».

### 2. Estructura grande: unidades, departamentos, entornos y ciclo de vida

| Tema | Cómo lo hacen | Fuente y fecha |
|---|---|---|
| Entornos y promoción | Microsoft Copilot Studio: agentes en entornos separados (desarrollo, pruebas, producción); se mueven con soluciones y **tuberías de promoción** (Pruebas, luego UAT, luego Producción); los destinos son «entornos administrados»; la versión que sube es de solo lectura; variables distintas por entorno; Copilot Studio Kit para puertas de calidad. | https://learn.microsoft.com/microsoft-copilot-studio/guidance/alm ; https://learn.microsoft.com/microsoft-copilot-studio/authoring-solutions-overview [proveedor, consultado 2026-12-07] |
| Versiones y catálogo | IBM: versionado semántico y registro de cambios al publicar. UiPath: versión, pausa y retroceso también de agentes de terceros. | Enlaces de la sección 1 |
| Carpetas con herencia | UiPath: lo que se despliega en una carpeta hereda sus permisos y políticas. Google: la política IAM se ata a la identidad del agente y a lo que el registro permite. | Enlaces de la sección 1 |
| Aprobación para publicar | Microsoft: solicitudes de agentes con revisión del administrador; UiPath: «quien hace / quien revisa». | https://learn.microsoft.com/microsoft-agent-365/admin/agent-requests ; UiPath (arriba) |

No encontré en ningún proveedor la frase «subdepartamentos con delegación» como producto con nombre: lo resuelven con grupos de identidad (Entra, Okta) a los que se atan políticas, y con jerarquías de unidades de negocio propias de cada plataforma [no verificado en detalle]. Eso significa que **un árbol de departamentos donde las reglas bajan solas es una ventaja si lo hacemos bien**, porque el cliente grande hoy lo arma a mano con grupos.

### 3. Gobierno y seguridad (lista del responsable de seguridad)

| Pregunta típica del CISO | Cómo responden | Fuente y fecha |
|---|---|---|
| ¿Se puede aplicar prevención de pérdida de datos a agentes? | Purview aplica sus políticas a un agente nombrándolo (como a un usuario) o por grupo; aviso: el agente **no sabe** que lo bloquearon, así que el dueño debe vigilar el efecto. Las etiquetas de sensibilidad cifradas solo llegan al agente si la etiqueta le da permiso explícito. | https://learn.microsoft.com/purview/ai-agent-365 ; https://learn.microsoft.com/microsoft-agent-365/admin/data-security [proveedor] |
| ¿Se puede detener un agente ya? | Microsoft, ServiceNow y Google: bloquear o suspender sin borrar (ver revisión competitiva anterior). | `competitive-review-2026-12-corporativo.md` |
| ¿Se prueba antes de publicar (evaluación, pruebas de ataque)? | Salesforce: Testing Center y trazas completas de cada conversación (entradas, razonamiento, llamadas al modelo, comprobaciones de seguridad); Microsoft: Copilot Studio Kit; Kore.ai: «gobierno antes de producción»; AWS: Evaluations. | https://www.salesforce.com/agentforce/command-center ; https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-bedrock-agentcore-policy-evaluations-preview [proveedor] |
| ¿Dónde viven los datos, quién tiene las llaves? | Residencia por región y claves propias: ver revisión anterior (Google, Writer). | Revisión anterior |
| Normativa | El plazo de la Ley de IA de la UE para sistemas de alto riesgo se aplaza (a 2027-12-02 para los de la lista del Anexo III, a 2028-08-02 para los integrados en productos); las fuentes difieren en si el aplazamiento ya está adoptado (un despacho lo daba por pendiente en mayo y otro por vigente en julio de 2026): conviene verificarlo en el Diario Oficial antes de prometer fechas a un cliente. Aun así, los compradores piden ya un **inventario de sistemas de IA con su clasificación de riesgo**. | https://www.gibsondunn.com/eu-ai-act-omnibus-agreement ; https://www.orrick.com/ja-JP/Insights/2026/07/EU-AI-Act-Update-Digital-Omnibus-Finalizes-8-Compliance-Changes [despachos, 2026] |
| Certificaciones | Lo mínimo de compra: SOC 2 Tipo 2, ISO 27001; cada vez más ISO 42001 (sistema de gestión de IA). No hallé una fuente que cuente cuántos compradores lo exigen; lo asumo por práctica común [no verificado]. | — |

### 4. Observabilidad y economía

| Proveedor | Modelo de cobro y de seguimiento | Fuente y fecha |
|---|---|---|
| Microsoft | «Copilot Credits» a 0,01 USD el crédito; paquetes de 25 000 créditos a 200 USD al mes; o pago por uso facturado al mes siguiente; el uso de personas con licencia de Copilot a menudo no se cobra; los créditos no usados no se acumulan. Agent 365 aparte (15 USD por usuario al mes, según la revisión anterior). | https://www.microsoft.com/licensing/guidance/Copilot-Credits ; https://learn.microsoft.com/microsoft-copilot-studio/faq-billing-licensing [proveedor] |
| Salesforce | «Flex Credits»: se cobra **por acción** (20 créditos = 0,10 USD); 500 USD por 100 000 créditos; sin acción no hay cobro; no se acumulan al siguiente término; «Digital Wallet» muestra el consumo casi en tiempo real con alertas por umbral. Agentforce Observability (antes Command Center): trazas, tasas de error, escalamientos, latencia, alertas. | https://www.salesforce.com/agentforce/pricing/ ; https://www.salesforce.com/pricing/flexible-buying-models/ ; https://www.salesforce.com/agentforce/command-center [proveedor] |
| Kore.ai, ServiceNow | Seguimiento de costos y valor dentro del centro de control; no pude confirmar detalles de cobro por centro de costo en ninguno de los dos. | Enlaces de la sección 1 |

Lo que **no** encontré en ningún proveedor, de forma pública: reparto de costos («chargeback») a **centros de costo** como pantalla de producto con nombre. Los grandes lo resuelven con etiquetas de facturación en su nube. Para un comprador de finanzas esto es un argumento de venta que podemos hacer nuestro.

### 5. Identidad y alta de personas a escala

Lo habitual (Microsoft Entra, Okta, Google): SSO por SAML u OIDC, SCIM para altas y bajas, y **grupos del directorio que deciden a qué unidad pertenece una persona y qué puede usar**; alta al primer acceso (JIT); varias organizaciones (grupos de empresas) bajo un mismo directorio. Dust, mencionado en la revisión anterior, sincroniza grupos por SCIM con espacios. Fuente general: documentación de Entra y Okta enlazada en la sección 1 [proveedor].

### 6. Distribución: dónde se encuentran empleados y agentes

Microsoft (Teams, Outlook, Agent Store), Google (galería de Gemini Enterprise), Salesforce (Slack y su CRM), ServiceNow (portal y chat de empleados) ponen al agente donde el empleado ya trabaja. Nuestra regla de v1 prohíbe las integraciones de un proveedor concreto; los equivalentes genéricos son: punto de acceso A2A y MCP propio para que **otras plataformas llamen a nuestros agentes**, buzón de correo de entrada (reenviar un correo a un agente), ventana web incrustable (widget) y API abierta con claves por departamento.

### 7. Cómo venden

- **Socios y mercado**: Workday (65+ socios y mercado de agentes), IBM (Agent Connect con socios), Salesforce (socios en su tienda). Es la forma de que el cliente grande encuentre agentes ya hechos para su industria. Fuentes: enlaces de la sección 1.
- **Precio**: lo que se ve es un precio base por persona más **consumo** (Microsoft, Salesforce), con precio de lista para pequeños y contrato a medida para grandes. Los grandes contratos de OpenAI y Anthropic no son públicos (revisión anterior).
- **Pilotos y centro de excelencia**: no encontré cifras fiables públicas; lo común en venta de empresa es un piloto en un departamento y luego expansión. No cito cifras porque no pude respaldarlas [no verificado].

---

## (b) Dónde estamos

Calificación por capacidad. «Archivo» = ruta que revisé.

| # | Capacidad de gran corporativo | Calificación | Evidencia y qué falta |
|---|---|---|---|
| 1 | Registro de agentes **creados aquí** con dueño, estado, versiones | tenemos | `agenthistory/`, `agentcatalog/`, responsable del agente (en camino) |
| 2 | Registro de agentes **externos** (de otra plataforma) | **no tenemos** | Ninguna coincidencia de A2A ni «tarjeta de agente» en backend ni frontend. Las conexiones (`connections/`, MCP propio) son para que **nuestros** agentes usen herramientas, no para registrar agentes ajenos |
| 3 | Identidad propia por agente, patrocinador y revisión periódica de accesos | a medias | Hay responsable y baja/recontratación; no hay credencial propia por agente que se rote, ni campañas de revisión de accesos |
| 4 | Política que se aplica en tiempo real a lo que hace un agente | tenemos (para los nuestros) | `trust/`, `controls/`, reglas de aprobación; para agentes externos no existe |
| 5 | Árbol de departamentos y subdepartamentos | **a medias** | Existe el árbol en `orgchart` (`Department` con `ParentID`, centro de costo, hasta 200 departamentos y 8 niveles, `orgchart/hierarchy.go`), pero **las oficinas (`offices.Office`, `offices/types.go:151`) son planas, sin padre**. El aislamiento, las reglas y los límites se aplican por oficina, no por rama. Dos modelos que no se hablan |
| 6 | Administración delegada por unidad y herencia de políticas | a medias | Delegación a líderes en camino; sin herencia por rama (el más estricto gana) porque no hay rama real |
| 7 | Entornos (desarrollo, pruebas, producción) y promoción | **no tenemos** | Hay historial de versiones con restauración y catálogo con estados (`agenthistory/`, `agentcatalog/catalog.go`: pendiente, publicado, en revisión), pero no entornos separados ni promoción entre ellos |
| 8 | Evaluación y pruebas antes de publicar | a medias | `quality/` y casos de oro existen y no están atados a publicar (ya anotado en la revisión anterior); sin pruebas de ataque |
| 9 | Prevención de pérdida de datos y etiquetas de sensibilidad | a medias | `sanitize/pii.go` solo detecta unos documentos de identidad; sin etiquetas por archivo |
| 10 | Auditoría, exportación, retención, retención legal | tenemos | `audit/`, `governance/`, `legalhold/` |
| 11 | Residencia de datos, claves propias del cliente | **no tenemos** | Solo bóveda de secretos (`vault/`); mención de «región de datos» y SOC 2 solo como idea en `docs/architecture/09-roadmap-fases.md:107` |
| 12 | Certificaciones (SOC 2, ISO 27001/42001) e inventario para la Ley de IA | **no tenemos** | Solo hojas de ruta (`docs/architecture/enterprise-and-ecosystem-roadmap.md:109`). Sin clasificación de riesgo por agente |
| 13 | Interruptor de parada y alertas de actividad inusual | tenemos | `controls/` |
| 14 | Costo por agente, persona, departamento | tenemos | `governance/reports.go` |
| 15 | Reparto a **centros de costo** (chargeback) | a medias | El campo `CostCenter` existe en cada departamento (`orgchart/types.go`) y hay reportes por departamento, pero ningún reporte ni exportación agrupa por centro de costo, y la factura no se divide |
| 16 | Precios de empresa (cientos de agentes y personas) | **no tenemos** | `policy/plans.go`: tres planes (Free, Pro 29 USD, Max 99 USD); **20 agentes** en todos los planes y en todo el sistema (`api/roles.go:17`, `maxAgentsPerOrg = 20`); **10 asientos** en Free y Pro y **50** en Max; 20 proyectos activos como máximo. Hay un plan «Free» y textos para personas solas, contrarios a `CLAUDE.md` |
| 17 | SSO | a medias | OIDC sí (`sso/oidc.go`, dominios y alta automática); **SAML no** (solo mencionado en documentos de planeación); sin mapeo de grupos del directorio |
| 18 | SCIM | a medias | Altas y bajas sí (`scim/`), pero los «grupos» son solo los **tres roles** (`scim/service.go:362-373`); no mapean a departamentos ni a oficinas |
| 19 | Varias empresas bajo un grupo (holding), consola del grupo | **no tenemos** | No encontré organizaciones padre/hijas en el backend |
| 20 | Observabilidad: trazas por agente, salud, SLA | a medias | Reporte de uso y alertas; sin vista de trazas de cada ejecución, sin objetivo de servicio ni exportación en formato estándar de observabilidad (solo CSV compatible con SIEM de la auditoría: `audit/audit_test.go:250`) |
| 21 | Distribución genérica (A2A/MCP de entrada, correo, widget, API abierta) | **no tenemos** | Hay API interna y webhooks (`webhooks`), no vi claves de API de uso público ni punto de acceso A2A. El chat `/asistente` y el portal sí |
| 22 | Mercado de agentes y socios | a medias | `agentcatalog/` interno de la empresa y paquetes por departamento; sin mercado de terceros ni socios |
| 23 | Interfaz y centro de mando de dirección | tenemos (en camino) | Panel de dirección excluido |
| 24 | Lista de IP permitidas, cierre remoto de sesiones | no tenemos | Ya anotado en la revisión anterior (filas 27 y 28) |

---

## (c) Qué debemos cambiar (lo que contradice el uso corporativo grande)

Cosas que **hoy estorban** a un corporativo de cientos de personas y agentes, o van contra `CLAUDE.md`:

1. **Tope de 20 agentes por empresa**, fijo en el código (`backend/internal/api/roles.go:17`, usado también en `agent_clone.go:73`, `agent_catalog.go:369`, `office_templates.go:700` y `teams.go:128`) y repetido en los tres planes (`policy/plans.go:70-74`). Un corporativo grande tiene cientos. El comentario del código dice que el tope «mantiene la oficina legible y la demo abierta»: es una decisión de demo, no de producto.
2. **Asientos de 10 a 50** (`plans.go`) y **un máximo de 20 proyectos activos**. Para este público son cifras de equipo pequeño.
3. **Plan «Free» y planes Pro/Max con precio de lista de 29 y 99 USD** (`plans.go:67-75`): son planes para una persona o un negocio pequeño, contrarios a la decisión del 2026-12-06. Un corporativo no compra con tarjeta; compra con contrato, por departamento, con consumo medido. El tope de gasto de IA «duro» por plan (12 y 45 USD al mes) tampoco sirve a ese cliente: lo que pide es un presupuesto por departamento y centro de costo, que ya está en camino.
4. **Oficinas planas.** Un solo nivel de oficinas contradice «departamento › subdepartamento » de `CLAUDE.md`. Mientras el árbol de `orgchart` y las oficinas sean dos modelos, las reglas no pueden «bajar por el árbol».
5. **Los «grupos» de SCIM son roles**, no departamentos: el departamento de TI de un banco no va a recrear a mano la pertenencia de 4 000 personas.
6. **Un solo ambiente por agente**: editar un agente que ya usan 300 personas cambia lo que ven de inmediato; un corporativo exige probar antes.
7. **Los agentes ya creados en otras plataformas no tienen dónde registrarse**: es la mitad de la meta («todos pasan por nosotros») y hoy no existe.
8. **Plantillas de rol que recomiendan Gmail, Calendar, LinkedIn, Slack, GitHub** (ya señalado en el análisis de uso, `roles/roles.go:143-147`) contradicen la regla de v1: deben recomendar solo formas genéricas.
9. **Textos y plantillas de «negocio pequeño»**: revisar landing, demos y registro. No pude revisar todo el frontend en esta pasada; lo anoto como tarea de limpieza (S).

---

## (d) Top 15 cambios, ordenados

Tamaño: S = unos días, M = 1-3 semanas, L = más de 3 semanas. «Vista»: E = empleado, L = líder de departamento, D = dirección, TI = administración de TI/seguridad. Las rutas son las que más probablemente se tocan; no hice el diseño detallado.

### 1. Registro de agentes externos (A2A, MCP y API) — L
- **Qué ve la persona**: TI y Dirección tienen una pantalla «Agentes de toda la empresa» con dos pestañas, «Creados aquí» y «De otras plataformas». Se registra uno pegando la dirección de su tarjeta de agente (A2A) o de su MCP, o rellenando un formulario (nombre, dueño, departamento, qué datos toca, para qué sirve). Cada agente externo tiene estado (activo, suspendido), dueño responsable, departamento y consumo. El empleado puede usarlo desde su chat si el líder lo autoriza.
- **Vista**: TI y D crean; L ve el de su rama; E solo usa.
- **Por qué lo exige un corporativo grande**: es el núcleo de Workday ASOR, Google Agent Registry, ServiceNow Control Tower, IBM y Microsoft Agent 365 (sección a.1).
- **Archivos**: nuevos `backend/internal/extagents/` y `backend/internal/api/external_agents.go`; migración; `frontend/src/components/registry/` (nuevo); enlace en `AdminMenu.tsx`. Reutiliza el cliente MCP de `connections/mcp`.
- **Paralelo**: sí, casi todo es código nuevo. Se apoya en #2 solo para el campo departamento (basta con el actual).

### 2. Árbol de subdepartamentos real, unido a las oficinas — L
- **Qué ve la persona**: en dirección, un organigrama con departamento › subdepartamento; el líder de «Cuentas por pagar» ve y administra su rama y solo la suya; crear un subdepartamento hereda reglas, límites y presupuesto del padre (el más estricto gana). La oficina 3D muestra la rama.
- **Vista**: D (estructura), L (su rama).
- **Por qué**: es la estructura de todas las grandes (carpetas de UiPath, grupos de Entra, sección a.2) y está escrito en `CLAUDE.md`.
- **Archivos**: `backend/internal/offices/{types,model,service,store,memstore}.go` (añadir padre), `backend/internal/orgchart/{hierarchy,service}.go` (unificar con el árbol existente), `backend/internal/governance/` (resolver política efectiva por rama), migración, `frontend/src/components/{org,offices,dept,direction}/`.
- **Paralelo**: **no**; toca el núcleo de oficinas. Es el cambio que más conviene hacer solo y primero, porque #6, #7 y #9 dependen de él.

### 3. Planes y precios de empresa para cientos de agentes — M
- **Qué ve la persona**: dirección ve su contrato: agentes y personas sin tope fijo, consumo del mes por departamento, avisos al acercarse al acuerdo. Desaparece el plan «Free» y los textos para persona sola; queda «Empresa» (precio base por persona más consumo medido, con compromiso anual y excedente por uso) y «Empresa a medida».
- **Vista**: D (y TI al comprar).
- **Por qué**: así venden Microsoft (créditos por consumo y paquetes), Salesforce (créditos Flex por acción) y los contratos a medida de los grandes (sección a.4).
- **Archivos**: `backend/internal/policy/plans.go`, `backend/internal/billing/`, `backend/internal/api/{roles,agent_clone,agent_catalog,office_templates,teams}.go` (quitar la constante 20 o hacerla un límite del plan), `frontend/src` (pantalla de plan y landing). Decisión del dueño pendiente: precio por persona, por agente o por consumo.
- **Paralelo**: sí con casi todo, salvo que `teams.go` y `agent_catalog.go` se tocan también en #1 (poco) y #11.

### 4. Entornos y promoción de agentes (desarrollo, pruebas, producción) — L
- **Qué ve la persona**: el líder edita un agente en «borrador»; lo prueba con un grupo pequeño; pide pasarlo a «producción». Quien lo aprueba ve las diferencias y el resultado de las pruebas; si algo sale mal, vuelve a la versión anterior en un clic. Los empleados siempre usan la versión de producción.
- **Vista**: L (crea y prueba), D/TI (aprueba para toda la empresa).
- **Por qué**: Copilot Studio exige tuberías con entornos administrados; UiPath con «quien hace / quien revisa» (sección a.2).
- **Archivos**: `backend/internal/agenthistory/`, `agentcatalog/catalog.go`, `quality/`, `application/` (ejecución usa solo la versión publicada), `frontend/src/components/{agents,quality}/`.
- **Paralelo**: sí con #1, #3, #5, #6; **secuencial con #11** (comparten catálogo y calidad).

### 5. SSO con grupos del directorio → departamentos y roles, y SAML — M a L
- **Qué ve la persona**: TI enlaza su directorio una vez: el grupo «Finanzas-CxP» pone a las personas en esa rama y con ese rol; al entrar por primera vez ya están en su departamento. Quien se va del directorio pierde acceso solo.
- **Vista**: TI.
- **Por qué**: es lo que hace Entra/Okta en todas las plataformas; hoy SCIM solo mueve roles (sección b, fila 18).
- **Archivos**: `backend/internal/scim/service.go` (grupos por departamento), `backend/internal/sso/{oidc,service,autojoin}.go` (leer grupos del token; SAML como parte nueva: archivo nuevo `sso/saml.go`), `backend/internal/orgchart/service.go` (colocar personas), `frontend/src/components/admin/AdminMembers.tsx`.
- **Paralelo**: sí con #1, #3, #4; mejor después de #2 para que el destino sea la rama.

### 6. Reparto de costos a centros de costo (chargeback) — M
- **Qué ve la persona**: finanzas descarga cada mes «uso por centro de costo» (agente, departamento, centro, importe), con el desglose del modelo y los créditos; dirección ve cuánto costó cada rama y puede fijar tope por centro.
- **Vista**: D (y L ve el suyo).
- **Por qué**: es la pregunta de compras y finanzas en todo despliegue de IA; los proveedores lo dejan a las etiquetas de la nube (sección a.4), así que una pantalla propia es diferenciador.
- **Archivos**: `backend/internal/governance/reports.go`, `backend/internal/orgchart` (`CostCenter` ya existe), `backend/internal/billing/`, `frontend/src/components/admin/{AdminReports,AdminSpend}.tsx`, `frontend/src/components/cost/`.
- **Paralelo**: sí, pero coordina con #2 (los totales por rama) y con #3 (factura); mejor tras #2.

### 7. Identidad propia por agente y revisión de accesos — M
- **Qué ve la persona**: cada agente tiene su identidad y credenciales propias (que se rotan y caducan); cada trimestre el líder recibe «revisa quién y qué tiene acceso» y confirma o quita; si el patrocinador se va, TI recibe un aviso y reasigna.
- **Vista**: L y TI.
- **Por qué**: Entra Agent ID (patrocinador, revisiones, atestación), Okta Agent SSO, Google (identidad por agente) (sección a.1). Sin esto, un auditor no acepta un agente con credenciales compartidas.
- **Archivos**: nuevo `backend/internal/accessreview/`, `backend/internal/vault/`, `backend/internal/connections/grants.go`, `frontend/src/components/security/`.
- **Paralelo**: sí (paquete nuevo); se enlaza con #1 para los externos.

### 8. Etiquetas de sensibilidad y prevención de fuga de datos por departamento — L
- **Qué ve la persona**: archivos con etiqueta (público, interno, confidencial, restringido); el líder elige qué etiquetas puede leer cada agente; el envío de algo restringido hacia un modelo o un destino externo se bloquea y avisa con claridad.
- **Vista**: TI y L.
- **Por qué**: Purview aplica DLP y etiquetas a agentes (sección a.3); es pregunta de toda revisión de seguridad.
- **Archivos**: `backend/internal/sanitize/`, `backend/internal/drive/`, `backend/internal/docindex/`, `backend/internal/governance/`, `frontend/src/components/{drive,security}/`.
- **Paralelo**: sí con #1, #3, #5; conflicto leve con #2 si las etiquetas se heredan por rama.

### 9. Modelos y herramientas permitidos por rama, con la política efectiva a la vista — M
- **Qué ve la persona**: TI y líderes ven «política efectiva» de un departamento: qué modelos, herramientas, conexiones y aprobaciones aplican, y de dónde vienen (empresa, rama o departamento). Se puede probar una política con casos antes de aplicarla.
- **Vista**: TI, D, L.
- **Por qué**: Glean prueba políticas antes de desplegar (revisión anterior); Google bloquea por defecto hasta que una política permite (sección a.1).
- **Archivos**: `backend/internal/governance/`, `backend/internal/policy/`, `backend/internal/api/llm.go` (modelos por departamento), `frontend/src/components/admin/AdminPolicies.tsx`.
- **Paralelo**: **no** con #2 (misma resolución por rama); hacerlo justo después.

### 10. Paquete de cumplimiento: inventario de IA, riesgo por agente e informe para auditores — M
- **Qué ve la persona**: TI descarga un informe con todos los agentes (propios y externos), su finalidad, datos que tocan, nivel de riesgo, dueño y fecha de última revisión: lo que pide la Ley de IA de la UE y un auditor de ISO 42001. Más el informe de postura de seguridad (ya anotado antes).
- **Vista**: TI y D.
- **Por qué**: ver normativa en a.3; la Ley de IA se aplaza pero los compradores ya piden el inventario. Las certificaciones (SOC 2 Tipo 2, ISO 27001 y 42001) son un proyecto de empresa, no de código; aquí solo se prepara la evidencia.
- **Archivos**: nuevo `backend/internal/compliance/` (ya existe la carpeta, revisar qué hay), `frontend/src/components/security/SecurityCenter.tsx`.
- **Paralelo**: sí; mejor tras #1 para incluir externos.

### 11. Puerta de publicación: pruebas de calidad y de ataque antes de salir — M
- **Qué ve la persona**: un agente solo pasa a producción si supera sus casos de oro y un conjunto de pruebas de abuso (intentos de sacarle datos, de saltarse reglas); el resultado se ve en la solicitud de publicación.
- **Vista**: L y D/TI.
- **Por qué**: Salesforce (Testing Center), Microsoft (Kit), AWS (Evaluations), Kore.ai (gobierno antes de producción) (sección a.3).
- **Archivos**: `backend/internal/quality/`, `agentcatalog/catalog.go`, `frontend/src/components/quality/`.
- **Paralelo**: **después de #4**.

### 12. Puntos de entrada genéricos: A2A y MCP propios, correo de entrada, widget web y API abierta — L
- **Qué ve la persona**: TI activa para un departamento una dirección que otras plataformas pueden llamar (A2A y MCP), una dirección de correo que entrega mensajes a un agente, un código para incrustar el chat en la intranet y claves de API con alcance acotado al departamento.
- **Vista**: TI.
- **Por qué**: es el equivalente genérico de Teams/Slack/Outlook (sección a.6) sin romper la regla de v1, y completa el «por aquí pasa todo»: otras plataformas pueden pedir cosas a nuestros agentes.
- **Archivos**: `backend/internal/api/` (nuevos archivos), `backend/internal/inboxes/`, `backend/internal/portal/`, `backend/internal/webhooks/`, `frontend/src/components/settings/`.
- **Paralelo**: sí.

### 13. Observabilidad por agente: trazas, salud y objetivos de servicio — M
- **Qué ve la persona**: por agente (propio o externo) y por departamento: ejecuciones, fallos, tiempo de respuesta, escalamientos, y un objetivo de servicio con alerta si se incumple; exportación en formato estándar de observabilidad para su propia herramienta.
- **Vista**: TI, D, L.
- **Por qué**: Agentforce Observability, Kore.ai, AWS AgentCore Observability (sección a.1 y a.4).
- **Archivos**: `backend/internal/governance/`, `backend/internal/audit/`, `backend/internal/counters/`, `frontend/src/components/{direction,cost}/`. Cuidado con la regla de la memoria: nada de «ahorro de N personas» en la vista del empleado; el valor solo en Dirección.
- **Paralelo**: sí; mejor tras #1 para incluir externos.

### 14. Varias empresas bajo un grupo (holding) y consola del grupo — L
- **Qué ve la persona**: la dirección de un grupo ve todas sus empresas, cada una con su propio SSO, retención y presupuesto, y fija reglas base que las filiales no pueden relajar.
- **Vista**: D del grupo.
- **Por qué**: es el caso de grupos empresariales y bancos; se apoya en directorios múltiples (sección a.5). No encontré organizaciones padre/hijas en el backend.
- **Archivos**: `backend/internal/auth/`, `backend/internal/tenantdata/`, `backend/internal/governance/`, `backend/internal/sso/`, `frontend/src/components/admin/`. Toca el núcleo de identidad.
- **Paralelo**: **no**; va al final y solo si #2 y #5 ya están.

### 15. Residencia de datos, claves propias del cliente e IP permitidas — L
- **Qué ve la persona**: TI elige región de datos, carga su propia clave de cifrado y limita desde qué redes se entra; cierra remotamente la sesión de un miembro.
- **Vista**: TI.
- **Por qué**: freno de compra en banca, salud y gobierno (Writer y Google lo ofrecen, revisión anterior).
- **Archivos**: `backend/internal/config/`, `backend/internal/objstore/`, `backend/internal/vault/`, `backend/internal/auth/`, despliegue (`deploy/vps`). Requiere infraestructura por región: es el más caro y puede ser un plan «dedicado».
- **Paralelo**: sí en código, pero depende de decisiones de infraestructura; no empezar antes de tener un cliente que lo pida.

**Fuera del Top 15, tareas pequeñas (S)**: limpiar plantillas de rol con proveedores concretos (c.8); revisar textos de «negocio pequeño» (c.9); mercado de agentes de socios y paquetes por industria (se arma sobre `agentcatalog/` y `deptpacks/` cuando haya socios); programa de piloto y centro de excelencia (es de venta, no de código: guía para el cliente, plantillas de piloto de 30 días por departamento).

### Qué se puede construir en paralelo sin pisarse

| Ola | Cambios | Por qué no chocan |
|---|---|---|
| Ola 1 (a la vez) | **#1 registro externo**, **#3 planes empresa**, **#4 entornos**, **#7 identidad de agentes**, **#12 puntos de entrada** | Cada uno vive en carpetas nuevas o distintas; el único cruce es `teams.go`/`agent_catalog.go` entre #3 y #4, resoluble avisando |
| Solo (núcleo) | **#2 árbol de subdepartamentos** | Toca `offices/` y `orgchart/`; nadie más debe editarlos a la vez |
| Ola 2 (tras #2) | **#5 SSO/SCIM por departamento**, **#6 chargeback**, **#9 política efectiva**, **#8 etiquetas**, **#13 observabilidad**, **#10 cumplimiento** | Dependen del árbol; entre sí tocan archivos distintos, salvo #6/#13 con `governance/reports.go` (hacer uno primero) y #9 con `governance/` (coordinar) |
| Después de #4 | **#11 puerta de publicación** | Comparte catálogo y calidad con #4 |
| Último | **#14 holding**, **#15 residencia y claves** | Núcleo de identidad e infraestructura |

### Los tres que haría primero

1. **#2 árbol de subdepartamentos real**, porque sin él no se cumple `CLAUDE.md` y varios cambios dependen de él.
2. **#1 registro de agentes externos**, porque es lo que hace «todos pasan por nosotros» y nadie en la categoría ha hecho ya el papel del neutral para empresas medianas-grandes que no son clientes de Microsoft ni Salesforce [mi juicio, no una afirmación de mercado].
3. **#3 planes de empresa**, porque hoy el tope de 20 agentes impide hasta una demostración con un corporativo.

---

## Límites de esta investigación

- Casi todas las fuentes son páginas del proveedor o resúmenes de búsqueda; no leí cada página completa ni probé ningún producto. Las fechas de disponibilidad (AWS Agent Registry, hojas de ruta de Microsoft, el plan de Okta) pueden haber cambiado; verifique antes de usarlas en una presentación.
- Gartner: vi resúmenes públicos (abstracts) y notas de segunda mano, no los informes completos.
- No encontré cifras públicas fiables sobre pilotos y centros de excelencia ni sobre qué porcentaje de compradores exige ISO 42001; lo dejé sin cifras.
- Del código revisé las carpetas indicadas con búsquedas dirigidas; el sistema de archivos era lento y no recorrí todo el frontend (no hice la revisión de textos de «negocio pequeño»).
