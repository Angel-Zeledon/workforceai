# Orquestación de agentes: cómo lo hace el mercado y qué montar en mymlflow

Fecha: 2026-12-13. Investigación solo lectura sobre el repo; web solo de docs oficiales y READMEs públicos.
Regla de licencia: aquí hay comportamientos y patrones en palabras propias, ni código ni texto copiado. La implementación será clean-room.

Leyenda de verificación:
- **[V]** leído en la página oficial durante esta sesión.
- **[S]** salió solo en el resultado de una búsqueda (snippet), sin abrir la página.
- **[NV]** no verificado: conocimiento previo o la página no lo cubría. No darlo por cierto.

---

## 0. Lo que ya existe en el repo (base para reutilizar)

Hecho en `main` (leído en código o inventario):
- **Pasarela LLM** `services/api/pycaret_server/llm_endpoints/` (gateway compatible con OpenAI, alias con fallback, presupuesto mensual, rate limit, tope de concurrencia, guard de egress, uso solo metadatos). Apagada por defecto.
- **LLMRouter** `llm/router.py` + `llm/consultations/*` (copilot, run_explanation, drift_analysis, deployment_risk_review...): todas son consultas **asesoras** que devuelven propuesta + razonamiento; nada ejecuta solo. `api/copilot.py` cae a reglas deterministas si no hay proveedor.
- **Evaluación LLM** `llm_eval/` (checks deterministas, juez LLM con veredicto JSON estricto, monitorización con muestreo, alertas).
- **RAG interno** `rag/` (BM25, embeddings densos apagados) y `ask_data/` (el LLM genera un DSL, lo ejecuta código propio, nunca código del modelo).
- **MCP**: `packages/mcp-server/mlflow_es_mcp` (~30 tools: datos, entrenamiento, registro, despliegue, predict, schedules, drift, fairness; `quick_train`, `deploy_best`, `explain_run`; las costosas piden `confirm`) y `mcp_gate.py` (admisión delante de `/mcp`: solo POST, clave `pck_` viva, presupuesto por IP y por clave, concurrencia por clave, demo/no verificados rechazados). Cada tool vuelve a la API REST con la clave del llamante, así que **la autorización es la de REST**.
- **Modelos desplegados como tools**: `api/agent_tools.py` (`GET /agent-tools`, `/agent-tools/{slug}` con columnas sin filas reales, tope 1000 filas por llamada).
- **Acciones tras evento** `actions/` (reglas trigger+condición+destino; destinos webhook/zapier/make/n8n/slack/telegram/email; firma HMAC, egress guardado, 3 reintentos, log de entregas).
- **Aprobaciones** `model_approvals.py` (N firmas, nadie firma lo suyo, aprobadores = admins + designados).
- **Scheduler** `scheduler.py` (APScheduler en la API; cron/intervalo). **Riesgo ya anotado en el inventario: sin lock de líder, con varias réplicas los jobs se duplican.**
- **Cola de trabajos** (Redis + claim atómico en BD; colas default, cpu-heavy, gpu, inference, agent, share) y **compute agents** (`agents/`, `api/agent_protocol.py`, `api/compute_agents.py`).

OJO con el nombre: `SRV/agents/` y "agent protocol" son **cómputo propio** (long-poll de una máquina del cliente que corre el motor PyCaret). No son agentes LLM. Conviene otro nombre de producto para lo nuevo.

Solo en ramas, no en `main` (verificado por `git ls-tree main`, no hay `genai/` ni `ragops/` en main; existen las ramas `feat/studio-v2-genaiops`, `feat/studio-v2-ragops`, `origin/feat/studio-v2-actions`, `origin/feat/studio-v2-mcpflow`). Lo que sigue sale de los `design-*.md`, no de código leído:
- **genaiops**: registro de prompts inmutable con alias, trazas con spans (`kind` llm/retrieval/tool/chain/agent/embedding), receptor OTLP/HTTP escrito a mano, feedback humano, jobs de juez sobre trazas, "traza a test set", plan limits de trazas. Gateway une `traceparent`.
- **ragops**: pipelines RAG desplegables vía gateway, evaluación de retrieval, **guardrails por endpoint** (pii/toxicity/jailbreak/json_schema con acciones off/flag/mask/block), sesiones de agente desde `session_id`, métricas de tools, simulación de conversaciones, playground.
- **mcpflow**: `quick_train`/`deploy_best` actúan sin `confirm` para llegar a 2-3 llamadas; la puerta humana es la aprobación del cliente MCP.
- No he comprobado si esas ramas están integradas en la rama de integración vigente ni su estado de tests.

Huecos relevantes para agentes (del inventario y diseños): no hay tracing estándar en main, no hay registro de prompts en main, no hay UI de agentes LLM ("REAL sin UI"), el scheduler no es multi-réplica, no hay ejecución de código del usuario (por diseño).

---

## 1. Plataformas, 6-10 líneas cada una

### 1.1 LangGraph (LangChain)
- **Unidad**: grafo de nodos y aristas sobre un estado compartido [V]. Un agente es un caso particular; también hay workflows deterministas.
- **Tools**: llamadas a función vía el ecosistema LangChain; soporte MCP [NV en esta sesión].
- **Estado/memoria**: checkpoints por hilo (`thread_id`); reanuda tras fallo o pausa; memoria corta (estado del hilo) y larga entre sesiones [V].
- **HITL**: `interrupt()` pausa el grafo, guarda estado y espera indefinidamente; se reanuda con un comando y el mismo hilo; el nodo se re-ejecuta desde el principio, así que los efectos laterales deben ir después o ser idempotentes [V].
- **Multi-agente**: la guía lista subagentes-como-tool, handoffs, skills cargables, router y workflow a medida; "supervisor" no aparece como patrón nombrado en esa página [V].
- **Triggers**: cron en el Agent Server (UTC; con hilo fijo o hilo nuevo por ejecución, con opción de borrar el hilo) [V]. Webhooks y background runs: no cubiertos en la página leída [NV].
- **Evaluación/trazas**: LangSmith (trazas, evaluación, monitorización) [V].
- **Guardrails**: no verificado [NV].
- **Despliegue**: Agent Server de LangSmith y Studio para prototipar [V].
- **Límite**: el reintento de nodos tras interrupt obliga a diseñar idempotencia.

### 1.2 CrewAI
- **Unidad**: dos capas. *Flows* (estructura, estado, control de flujo orientado a eventos) y *Crews* (equipos de agentes con rol que colaboran/delegan dentro de un paso del flow) [V].
- **Flow**: marcadores de inicio, escucha y router; combinadores "todos/alguno"; estado dict o tipado [V].
- **Tools**: "cualquier API, base de datos o herramienta local" [V]; MCP no verificado en esta sesión [NV].
- **Estado/memoria**: persistencia de estado de flow (SQLite por defecto), reanudar o bifurcar desde un estado guardado [V]. Memoria única con ámbitos jerárquicos tipo ruta, recuperación por mezcla de similitud, recencia e importancia, el LLM decide guardar/actualizar/borrar [V].
- **HITL**: feedback humano que pausa el flow y puede mapear la respuesta a un resultado que dispara un listener [V].
- **Multi-agente**: delegación dentro del crew; procesos secuencial/jerárquico [NV].
- **Triggers/despliegue (plataforma AMP)**: cada despliegue es una "automatización" con API propia, triggers por horario, evento de app o REST, trazas (con redacción de PII), RBAC por automatización/tool/conexión, y un "Agent Control Plane" con políticas de organización (coste, PII) [V]. HITL y guardrails en la plataforma: no cubiertos [NV].
- **Límite**: la memoria depende del LLM para clasificar y deduplicar (coste y no determinismo en cada guardado).

### 1.3 AutoGen / Microsoft Agent Framework (MAF)
- **AutoGen**: el repo está **archivado y de solo lectura**, sin mantenimiento; el sucesor recomendado es MAF [V]. No construir sobre AutoGen.
- **Unidad MAF**: *agentes* (bucle LLM+tools) y *workflows* basados en grafo con rutas de ejecución explícitas; criterio oficial: agente si la tarea es abierta, workflow si los pasos están definidos; "si puedes escribir una función, hazlo" [V].
- **Tools**: funciones, servidores MCP (también alojados), middleware que intercepta acciones del agente [V].
- **Estado/memoria**: sesión de agente para estado, proveedores de contexto para memoria, checkpointing de workflows para pausas largas [V/S]. Un "harness agent" trae planificación/todos, compactación de contexto, memoria y aprobación "no volver a preguntar" [V].
- **HITL**: tools que requieren aprobación pausan el workflow; el cliente recibe una solicitud de aprobación y responde [V].
- **Multi-agente**: cinco orquestaciones integradas: secuencial, concurrente, handoff, chat de grupo y Magentic (un manager coordina especialistas) [V].
- **Triggers**: no cubiertos [NV]. **Trazas**: telemetría y observabilidad citadas como parte del marco (OpenTelemetry [NV en detalle]).
- **Despliegue**: .NET, Python y Go (Go en preview); alojable como agente hospedado en Foundry [V].
- **Límite**: aviso explícito de responsabilidad propia sobre sistemas de terceros y mitigaciones de IA responsable.

### 1.4 OpenAI Agents SDK
- **Unidad**: el agente (LLM + instrucciones + tools); orquestación por handoffs y agentes-como-tool [V].
- **Tools**: funciones con esquema automático, tools alojadas, servidores MCP junto a las funciones [V].
- **Estado/memoria**: *sessions* para memoria entre turnos; el estado de ejecución pausada se serializa y se guarda en servidor [V].
- **HITL**: cada tool declara si necesita aprobación (fija o decidida por función por llamada); la ejecución se pausa y lista las interrupciones (también las de handoffs y agentes anidados); se aprueba o rechaza (con mensaje) y se reanuda; **aviso oficial: aprobar no garantiza ejecutar una sola vez, usar claves de idempotencia** [V].
- **Multi-agente**: handoffs frente a manager que coordina especialistas [V].
- **Guardrails**: de entrada (primer agente), de salida (agente final) y de tool; modo paralelo (menos latencia, pero el agente puede haber gastado tokens o ejecutado tools antes del corte) o bloqueante; "tripwire" que aborta [V].
- **Trazas/evaluación**: trazas de llamadas, tools, guardrails y handoffs; los fallos grabados se convierten en evaluaciones repetibles [V].
- **Extras**: agentes en sandbox aislado y voz en tiempo real [V]. **Triggers y servicio alojado**: no hay (es un SDK) [NV].

### 1.5 Claude Agent SDK (Anthropic)
- **Unidad**: el bucle del agente (planificar, llamar tools, decidir que acabó), como librería Python/TS con las herramientas de Claude Code [V].
- **Tools**: integradas (ficheros, comandos, web), MCP, tools propias en proceso, plugins que empaquetan skills/agentes/hooks/MCP [V].
- **Estado/memoria**: sesiones que se reanudan o bifurcan; memoria y skills desde ficheros del proyecto/usuario [V].
- **HITL y permisos**: evaluación en orden fijo: hooks, reglas de denegación, reglas de "preguntar", modo de permisos, reglas de permitir, callback de aprobación en tiempo de ejecución; modos default/dontAsk/acceptEdits/plan/auto/bypass; una tool propia puede marcarse "siempre preguntar" [V]. Dato de diseño útil: lo auto-aprobado **no llega** al callback, así que los controles críticos van en hooks previos a la tool [V].
- **Multi-agente**: subagentes con contexto aislado (solo vuelve su mensaje final), ejecución en paralelo o en background, tools restringidas por subagente, modelo por subagente, límites de turnos [V]. Topes configurables de **profundidad (3 por defecto), concurrencia y gasto** que impiden nuevos subagentes al alcanzarse [V]. Para cientos de agentes, una tool de workflow que orquesta desde un script fuera del contexto [V].
- **Triggers**: modo no interactivo por CLI; no hay planificador propio documentado [NV].
- **Despliegue**: librería en tu proceso, o *Managed Agents* alojados por Anthropic (sandbox en la nube o autoalojado) [V].
- **Trazas/evaluación**: stream de mensajes con coste total por consulta; sistema de trazas propio no verificado [NV].

### 1.6 n8n
- **Unidad**: workflow de nodos; el nodo AI Agent es un nodo más con sub-nodos de modelo, tools y memoria [S/V parcial: la página índice lista agentes, cadenas, tools, memoria y vector DB].
- **Tools**: nodos de integración como tools, nodo cliente MCP (un clic desde registro) y **MCP Server Trigger** para exponer workflows como tools MCP [V/S]. El Trigger MCP funciona en queue mode con una sola réplica de webhook; con varias hay que enrutar todo `/mcp*` a una dedicada [S].
- **Memoria**: nodos de memoria [V índice]; detalle [NV].
- **HITL**: "añadir paso de revisión humana" en la conexión agente-tool; la aprobación puede ir por canal distinto al chat (Slack, Gmail, Teams, chat de n8n); funciona con sub-agentes; el prompt debe explicar qué pasa si se deniega [S].
- **Multi-agente**: agente usado como tool de otro [S]. **Triggers**: es su fuerte (webhook, horario, eventos de apps) [NV detalle].
- **Evaluación**: sección de evaluaciones para probar workflows de IA [V índice]. **Guardrails**: no verificado [NV].
- **Despliegue**: autoalojado; queue mode con workers [S]. **Límite**: persistencia larga de conexiones MCP condiciona la escala horizontal.

### 1.7 Dify
- **Unidad**: *workflow* y *chatflow* de nodos (LLM, agente, clasificador de preguntas, condicional, iteración, bucle, código, HTTP, **entrada humana**, tool, recuperación de conocimiento...) [V lista de páginas].
- **Triggers**: nodos de disparo por horario, webhook e integración [V lista].
- **Tools/MCP**: nodo Tool con autorización; Dify puede publicarse **como servidor MCP**; hay plugins y marketplace [V].
- **Entrada humana**: nodo con canales de entrega (Slack, Teams, Feishu, DingTalk, WeCom) y contactos [V lista].
- **Agentes externos**: conectar un agente propio y envolverlo en endpoint A2A [V lista].
- **Conocimiento**: base de conocimiento con chunking, métodos de índice, conectores, metadatos, escáner de malware de ficheros [V lista].
- **Trazas**: dashboard, logs e integración con LangSmith, Langfuse, Opik, Weave, Arize, Phoenix, OpenTelemetry; sistema de anotaciones [V lista].
- **Despliegue**: Community autoalojable con Docker Compose, Cloud, y Enterprise con múltiples espacios, SSO, control de acceso y auditoría; API REST y CLI (`difyctl`) [V].
- Detalle de semántica de cada nodo: [NV] (solo leí títulos).

### 1.8 Flowise
- **Estado del proyecto: el README del repo dice que está archivado y de solo lectura** [V]. Es una señal: no tomarlo como referencia viva; sí como referencia de patrones.
- **Unidad**: Chatflow y Agentflow (v2) con nodos nativos [S].
- **Multi-agente**: tutorial supervisor + workers con nodos Loop que devuelven la salida al supervisor y un máximo de iteraciones (ejemplo: 5) [S].
- **HITL**: nodo Human Input que pausa hasta aprobar/rechazar, y ajuste "requerir entrada humana" en tools; el rechazo puede volver al agente con feedback [S].
- **Despliegue**: npm/Docker, API con Swagger, licencia Apache-2.0, Flowise Cloud [V].
- Memoria, MCP, evaluaciones, trazas: [NV]. No pude abrir `docs.flowiseai.com` (fallo de DNS); lo de Agentflow v2 viene de snippets.

### 1.9 Databricks (Agent Bricks / Mosaic AI)
- **Unidad**: cualquier agente hecho con cualquier framework, con/sin estado; se recomienda envolverlo en una interfaz de respuesta de MLflow [V]. *Knowledge Assistant* (preguntas sobre documentos con citas, RAG) y *Multi-Agent Supervisor* existen, pero la doc actual marca el Supervisor como **legacy**, no recomendado para sistemas nuevos; apunta a Genie Agents (low-code) y a la CLI de Agent Bricks (código) [S].
- **Tools**: servidores MCP (gestionados, propios, externos), MCP de Genie para preguntar a datos gobernados, búsqueda gestionada, sandbox para código del agente [V]. El Supervisor coordinaba Genie spaces, endpoints de agente, funciones de Unity Catalog y MCP [S].
- **Estado**: Agent Runtime con servidor duradero (síncrono, streaming, background, recuperación ante caídas); memoria y sesiones sobre Lakebase [V].
- **Gobierno**: "Unity Gateway" gobierna acceso a modelos, MCP y skills con guardrails, rate limits y uso; permisos del sandbox siguen Unity Catalog; trazas almacenables en Unity Catalog [V].
- **Evaluación/trazas**: MLflow Tracing por paso; jueces LLM, scorers propios y feedback de expertos en desarrollo y producción; sesiones de etiquetado sobre trazas [V].
- **Autorización**: de aplicación (service principal compartido) o del usuario (on-behalf-of) [V].
- **HITL/triggers**: no cubiertos en lo leído [NV].
- **Lección**: es la plataforma más cercana a mymlflow (ML + GenAI + gobierno); su pegamento es traza + gateway + registro.

### 1.10 Azure AI Foundry Agent Service
- **Unidad**: tres tipos de agente: *prompt* (solo configuración), *voz* y *hospedado* (tu código/contenedor con LangGraph, MAF, OpenAI SDK o Claude SDK); o llamar la API de respuestas con agente efímero [V].
- **Tools**: búsqueda web/de ficheros, intérprete de código, funciones, OpenAPI, servidores MCP; **Toolbox**: conjunto curado de tools con un único endpoint MCP gestionado, autenticación, gobierno y versionado centralizados [V]. Auth de tools: clave, Entra (identidad del agente), paso de OAuth del usuario [V].
- **Estado**: conversaciones gestionadas; estado persistente por sesión en agentes hospedados; Cosmos DB propio para estado [V].
- **Trazas/evaluación/optimización**: trazado extremo a extremo, métricas, evaluaciones, simulación de conversaciones, "agent optimizer" (preview) que propone instrucciones y descripciones de tools mejores [V].
- **Seguridad**: identidad Entra dedicada por agente, RBAC, filtros de contenido con defensa contra inyección (incl. cruzada), red privada [V].
- **Publicación**: versionado automático, rollback, endpoint estable, distribución en Teams/Copilot y registro de agentes, protocolo A2A v1.0 GA [V].
- **Multi-agente/HITL/triggers en Foundry**: no hallé página oficial concreta [NV]; la aprobación de tool viene de MAF [S].

### 1.11 Amazon Bedrock AgentCore (y Bedrock Agents clásico)
- **Estado**: Bedrock Agents "Classic" ya **no admite altas nuevas** (mantenimiento); la vía actual es AgentCore con agentes definidos en código (p.ej. Strands) [V].
- **Servicios modulares**: *Harness* (bucle gestionado, microVM por sesión), *Runtime* (serverless, aislamiento de sesión, cualquier framework y protocolos MCP y A2A), *Memory* (corta y larga, compartible entre agentes), *Gateway* (APIs/Lambda a tools MCP), *Identity*, *Code Interpreter*, *Browser*, *Observability* (OpenTelemetry), *Evaluations* (sesiones, trazas, spans), *Optimization* (recomendaciones, bundles versionados, A/B con tráfico dividido), *Policy* (reglas deterministas estilo Cedar que interceptan **cada llamada a tool** antes de ejecutarse), *Registry* (catálogo gobernado de agentes, MCP, tools, skills con flujo de revisión y aprobación) [V].
- **Clásico**: grupos de acciones (APIs), bases de conocimiento, plantillas de prompt por fase, trazas del razonamiento, versiones y alias [V].
- **HITL/triggers/multi-agente nativos**: no cubiertos en lo leído [NV] (el clásico tenía colaboración multiagente, no verificado aquí).
- **Lección**: el diseño modular (cada capacidad separable) y **Policy fuera del LLM** es el patrón más limpio.

### 1.12 Google Vertex AI Agent Builder / ADK
- **Unidad (ADK)**: agentes LLM; agentes de workflow secuencial, paralelo y bucle; grafos de workflow deterministas [V]. Multi-idioma (Python, TS, Go, Java, Kotlin) y multi-modelo [V].
- **Tools**: funciones, MCP, OpenAPI, integradas (búsqueda); un agente puede exponerse como servidor MCP [V].
- **Estado/memoria**: sesiones, estado, eventos y memoria; compresión de contexto y caché [V]. En Agent Engine: *Sessions* y *Memory Bank* (memorias a largo plazo por identidad, con extracción personalizable, TTL, y decisión de crear/actualizar/borrar); la doc advierte de **envenenamiento de memoria** y sugiere inspeccionar prompts con Model Armor [S].
- **HITL**: confirmación de acciones de tool antes de ejecutar [V].
- **Evaluación**: criterios, simulación de usuario y de entorno, métricas propias, optimización [V]. **Guardrails**: callbacks/plugins y guardrails para agentes en vivo [V, superficial].
- **Despliegue**: contenedor propio, Agent Runtime, Cloud Run o GKE; A2A para interoperar [V].
- **Triggers**: no verificados [NV]. La página de producto no se cargó (truncada), el resto es de docs de ADK.

---

## 2. Síntesis: las 10 capacidades de una plataforma de agentes seria

1. **Definición declarativa y versionada del agente** (instrucciones, modelo, tools, límites) y unidad de orquestación: bucle libre o workflow determinista; el mercado converge en "workflow para lo conocido, agente para lo abierto".
2. **Registro de tools con protocolo estándar** (MCP + funciones + OpenAPI), con autenticación por tool y catálogo gobernado.
3. **Estado duradero y reanudable** (checkpoint por hilo/sesión; ejecuciones que sobreviven a reinicios; idempotencia).
4. **Memoria** (corta por sesión, larga con ámbito/TTL, con defensa ante envenenamiento).
5. **Aprobación humana** pausando la ejecución, con canal externo (Slack/email/Teams) y decisión aprobar/rechazar/editar.
6. **Multi-agente** (agente-como-tool/subagente primero; handoff, supervisor y paralelo después) con topes de profundidad, concurrencia y gasto.
7. **Triggers y planificación** (cron, webhook, evento de la plataforma, API; ejecución en background).
8. **Trazas y evaluación** (spans estándar, jueces, dataset desde trazas, regresiones; feedback humano).
9. **Guardrails y políticas** (entrada/salida/tool, PII, inyección, reglas deterministas previas a cada tool, presupuesto, rate limits, permisos por rol).
10. **Despliegue y gobierno** (endpoint estable versionado, identidad propia del agente, RBAC, auditoría, registro/publicación, interoperabilidad MCP/A2A).

### Tabla capacidad x quién (solo marcas respaldadas por lo leído)

Leyenda: **S** = documentado como cubierto [V/S]; **p** = parcial o superficial; **?** = no verificado en esta sesión; **-** = no aplica / no existe según lo leído.

| # Capacidad | LangGraph | CrewAI | MAF | OpenAI SDK | Claude SDK | n8n | Dify | Flowise (archivado) | Databricks | Foundry | AgentCore | Vertex/ADK |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 Definición / unidad | S grafo | S flow+crew | S agente+workflow | S agente+handoff | S bucle | S workflow | S workflow/chatflow | S agentflow | S cualquier framework | S prompt/hospedado | S Harness/Runtime | S LLM+workflow |
| 2 Tools / MCP | p (MCP ?) | p (MCP ?) | S | S | S | S cliente+servidor | S (también servidor MCP) | ? | S | S Toolbox | S Gateway | S |
| 3 Estado duradero | S | S | S checkpoint | S RunState | S sesiones | p | ? | ? | S | S | S | S |
| 4 Memoria | S | S | S | S sessions | S ficheros/sesión | p | p | ? | S Lakebase | S | S | S Memory Bank |
| 5 HITL / aprobación | S interrupt | S feedback | S | S | S permisos+callback | S | S nodo | S nodo | ? | p (vía MAF) | ? (Policy sí) | S confirmación |
| 6 Multi-agente | S | S | S 5 patrones | S | S subagentes | p | p | S supervisor | p (legacy) | ? | ? | S |
| 7 Triggers | S cron | S plataforma | ? | - | p (CLI) | S (núcleo) | S | ? | ? | ? | ? | ? |
| 8 Trazas / eval | S LangSmith | S | p | S | p | p eval | S integraciones | ? | S MLflow | S | S | S eval |
| 9 Guardrails / políticas | ? | p control plane | p middleware | S 3 tipos | S permisos/hooks/gasto | ? | ? | ? | S gateway | S filtros | S Policy | p |
| 10 Despliegue / gobierno | S Agent Server | S AMP | p (vía Foundry) | - (SDK) | p (Managed Agents) | S queue mode | S Enterprise | p | S | S | S | S |

Lectura rápida: nadie cubre todo en abierto; los **cloud** (Foundry, AgentCore, Databricks) separan claramente runtime, tools, identidad, trazas y políticas; los **frameworks** (LangGraph, MAF, ADK, SDKs) dan 1-6; los **low-code** (n8n, Dify) ganan en triggers, HITL con canal y publicación.

### Patrones repetidos que conviene copiar (comportamiento, no código)
- La aprobación **pausa y persiste** el estado; reanudar es otra llamada; los efectos externos se protegen con idempotencia (lo dicen LangGraph y OpenAI).
- La política que decide "esta tool puede ejecutarse" es **determinista y previa** al LLM (AgentCore Policy, hooks del Claude SDK, reglas deny antes de cualquier modo).
- Los topes de **profundidad, concurrencia, pasos y gasto** son parámetros del agente, no del prompt.
- Un **toolbox/gateway** único versionado por el que pasan las tools (Foundry Toolbox, AgentCore Gateway, Unity Gateway).
- **Trazas primero**: de la traza salen el dataset de evaluación, el juez y la regresión.

---

## 3. Arquitectura mínima recomendada para mymlflow ("agentes para cualquier cosa")

Principio rector, que ya es regla del repo (AGENTS.md): **el LLM propone, el humano aprueba, el motor determinista ejecuta**. Eso coincide con el patrón del mercado de aprobación y política previa, así que no hay conflicto de producto.

Nombre: no usar "agent" a secas (choca con compute agents). Propuesta de trabajo: **Assistants** o **Autopilots**; decisión del dueño.

### 3.1 Piezas (todo reutiliza algo existente)

| Pieza | Qué es | Reutiliza |
|---|---|---|
| **A. AgentSpec** | Definición versionada e inmutable por versión: instrucciones (referencia a prompt del registro, `name@version`), alias de endpoint del gateway, lista de tools permitidas, límites (pasos, tiempo, USD, profundidad), política de aprobación, triggers. Un mismo JSON válido desde UI, API, MCP y SDK (mismo principio que `RunConfig`). | registro de prompts (genaiops), `llm_endpoints` alias |
| **B. Registro de tools** | Catálogo con esquema, clase de riesgo (`read` / `write` / `destructive`), alcance necesario y si exige aprobación. Fuentes iniciales: las ~30 tools del MCP, `agent_tools` (modelos desplegados), pipelines RAG, `ask_data` (DSL seguro), destinos de `actions`. MCP externo entra después, tras un gate como `mcp_gate`. | MCP server, `agent_tools`, `actions`, `rag` |
| **C. Ejecutor** | Bucle acotado del lado servidor: llama al gateway, valida cada tool call contra la política (B), la ejecuta **con la clave con scope del propio agente** (no la del usuario), registra el paso. Cada paso se persiste (checkpoint) para pausar/reanudar y sobrevivir a reinicios. Corre en el worker, cola nueva `assistants` (no la `agent`). | worker/cola Redis, scopes de API key, ratelimit |
| **D. Aprobaciones** | Una tool `write`/`destructive` crea una solicitud y **pausa** el run. El aprobador decide por UI o por canal externo; reanudar = continuar desde checkpoint. Generalizar el patrón de `model_approvals` (nadie firma lo suyo, N firmas opcional). Idempotency key por tool call. | `model_approvals`, `actions/destinations` (Slack/email), `idempotency.py` |
| **E. Triggers** | Manual/API, cron, evento de plataforma (drift.alert, retrain.finished, prediction.completed, deployment.error) y webhook entrante firmado. | `scheduler.py`, `webhooks.fire_event`, `actions/dispatch` |
| **F. Trazas y evaluación** | Cada run = una traza; paso LLM = span `llm`, tool = span `tool`, el run = `agent`. Feedback humano, juez sobre trazas, "traza a test set" para regresión antes de publicar una nueva versión del AgentSpec. | genaiops (trazas, jueces), `llm_eval`, ragops (sesiones, simulación) |
| **G. Guardrails** | Tres capas: (1) política determinista de tools (B), (2) guardrails de entrada/salida por agente (PII, inyección, JSON schema) con acciones flag/mask/block, (3) topes de gasto y pasos. Salidas del LLM tratadas como datos no confiables. | ragops guardrails, `redaction.py`, `prompt_safety.py`, guard de egress, plan limits |
| **H. Publicación** | Un AgentSpec publicado se sirve como endpoint estable versionado (mismo modelo mental que `Deployment`: una versión concreta, sin "moving target") y se expone como tool MCP. A2A queda como fase posterior. | `Deployment`, MCP server |

### 3.2 Alcance deliberadamente recortado (primera versión)
- **Multi-agente**: solo *agente-como-tool* con profundidad máxima 1-2 y concurrencia baja, más **workflows fijos** (secuencial y paralelo de pasos). Handoff, supervisor libre y chat de grupo fuera: la propia doc de Databricks degradó su supervisor y Flowise/AutoGen están archivados; los frameworks vivos recomiendan workflow cuando se conocen los pasos.
- **Memoria**: estado del run + notas por agente con ámbito y TTL. Memoria larga automática con extracción por LLM fuera (riesgo de envenenamiento documentado por Google).
- **Sin ejecución de código arbitrario** (el repo lo prohíbe por diseño y el inventario lo confirma); si se quiere, sandbox aparte y más adelante.
- **Sin editor visual de grafos** al inicio: AgentSpec en formulario + JSON; la UI mínima es lista, detalle de run con traza, bandeja de aprobaciones.

### 3.3 Prerrequisitos y riesgos (del repo)
1. **Lock de líder del scheduler**: hoy con 2 réplicas los jobs se duplican; un agente con cron duplicaría coste y acciones. Resolver antes de los triggers cron.
2. **Tracing y prompts no están en `main`**: viven en ramas (genaiops, ragops). El plan depende de integrarlas primero.
3. **Gateway apagado por defecto** y por-workspace: el agente debe fallar con un código claro si no hay endpoint.
4. **Idempotencia en reanudación**: mismo riesgo que avisan LangGraph y OpenAI; toda tool `write` necesita clave idempotente.
5. **Autorización**: el agente debe tener identidad y scope propios (patrón Entra por agente / Policy de AgentCore); evitar que herede la clave completa del usuario.
6. **Coste**: tope de USD por run y por día desde el presupuesto del gateway; sin él, un bucle puede gastar sin límite.
7. **Inyección vía datos**: columnas de datasets, documentos RAG y resultados de tools son texto no confiable; ninguna acción destructiva depende solo de texto del LLM.
8. **Cuotas de plan** (`PlanLimits`): añadir límites de agentes, runs/día y pasos para evaluación, como se hizo con trazas.

### 3.4 Orden sugerido de construcción
1. Integrar genaiops/ragops en la rama base (prompts + trazas + guardrails).
2. Lock de líder en el scheduler.
3. Registro de tools con clases de riesgo (sobre MCP/agent_tools existentes) + política determinista.
4. Ejecutor con checkpoints + una tool `read` y un agente de ejemplo (solo lectura, p.ej. explicar un run o revisar drift).
5. Aprobaciones y tools `write` (re-entrenar, desplegar, enviar acción).
6. Triggers por evento y cron; publicación como endpoint/MCP.
7. Evaluación de regresión por versión y UI.

---

## 4. Qué NO está verificado (lista explícita)
- Soporte MCP de LangGraph y CrewAI; webhooks/background runs de LangGraph; guardrails de LangGraph; HITL y guardrails de la plataforma CrewAI; procesos jerárquicos de CrewAI.
- Triggers de MAF, Foundry, AgentCore, Vertex y Databricks; HITL de Databricks y AgentCore; multi-agente nativo de Foundry y AgentCore; HITL de Foundry (solo vía MAF, por snippet).
- Detalles internos de n8n (memoria, triggers, guardrails), de Dify (solo leí títulos de páginas) y de Flowise (no pude abrir su dominio de docs; Agentflow v2 por snippets; el README dice archivado).
- Estado actual de Databricks Supervisor Agent: unos resultados dicen legacy, otros beta; la ruta directa de doc dio 404.
- Página de producto de Vertex Agent Builder: llegó truncada; usé docs de ADK y snippets de Agent Engine.
- Precios y cuotas: fuera de alcance. Límites de escala concretos de cada plataforma: no medidos.
- Fechas: las páginas de Microsoft muestran actualización oct-dic 2026; el resto sin fecha visible. "Finales de 2026" es una inferencia, no una fecha comprobada por plataforma.
- Del repo: no he ejecutado nada; el estado de las ramas genaiops/ragops/actions/mcpflow sale de sus documentos de diseño y de `git branch`, no de pruebas ni de código leído; no leí `llm/router.py` ni `agents/service.py` más allá de sus cabeceras.

## 5. Fuentes (docs oficiales y READMEs, consultadas 2026-12-13)
- LangGraph: docs.langchain.com (overview, interrupts, langchain multi-agent, langsmith cron-jobs)
- CrewAI: docs.crewai.com (introduction, flows, memory), docs-platform.crewai.com (introduction)
- Microsoft: learn.microsoft.com/agent-framework (overview, workflows/orchestrations), github.com/microsoft/autogen
- OpenAI: openai.github.io/openai-agents-python (home, human_in_the_loop, guardrails)
- Anthropic: code.claude.com/docs/en/agent-sdk (overview, permissions, subagents)
- n8n: docs.n8n.io (advanced-ai, human-in-the-loop-tools, mcpTrigger), por búsqueda
- Dify: docs.dify.ai (introduction, llms.txt)
- Flowise: github.com/FlowiseAI/Flowise y docs por búsqueda
- Databricks: docs.databricks.com (agent-bricks, agent-framework/author-agent), búsqueda para Supervisor y Knowledge Assistant
- Azure: learn.microsoft.com/azure/ai-foundry/agents/overview
- AWS: docs.aws.amazon.com (bedrock-agentcore devguide, bedrock agents)
- Google: adk.dev, cloud.google.com/agent-builder (Memory Bank y Sessions por búsqueda)
