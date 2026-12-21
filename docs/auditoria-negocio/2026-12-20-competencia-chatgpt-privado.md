# Competencia: ChatGPT privado para corporativos (2026-12-20)

Investigación web para el giro de Office a «el ChatGPT/Claude privado de la empresa». [mkt] = afirmación del propio proveedor; [conf.] = sin confirmar.

Hallazgos (diciembre de 2026). Muchas afirmaciones vienen de páginas del propio proveedor y las marco como **[mkt]**. Lo marcado **[conf.]** tiene versiones contradictorias o sin confirmar.

## 1. Tabla comparativa

| Producto | ¿On-prem? | Modelo | Lo que destaca | Punto débil |
|---|---|---|---|---|
| **Open WebUI** (+Enterprise) | Sí, en Docker/K8s | Cualquiera (Ollama, OpenAI-compatible) | Grupos que solo suman permisos y modelos limitados por grupo; SCIM; citas numeradas; biblioteca de prompts con `/`; Channels y Notes | Marca blanca solo con licencia Enterprise; la propia documentación se contradice sobre si SCIM/LDAP son gratis [conf.] ([1](https://docs.openwebui.com/enterprise.md), [2](https://docs.openwebui.com/features/authentication-access)) |
| **LibreChat** | Sí | Cualquiera | Roles a medida con matriz de permisos; permisos por recurso; MCP por rol (usar, crear, compartir); **saldo de tokens por usuario** con transacciones | Pensado para técnicos; panel de administración reciente ([3](https://www.librechat.ai/docs/configuration/access_control), [4](https://www.librechat.ai/docs/configuration/token_usage)) |
| **AnythingLLM** | Sí (Docker con varios usuarios) | Cualquiera | Espacios de trabajo con sus documentos; agentes con MCP | Solo 3 roles; SSO solo en la versión de pago; poca auditoría ([5](https://github.com/mintplex-labs/anything-llm)) |
| **Onyx** (antes Danswer) | Sí | Cualquiera | Más de 40 conectores que **copian los permisos de cada fuente** [mkt]; Deep Research; respuestas que no se pierden al cerrar la pestaña | Los permisos avanzados van con licencia Enterprise ([6](https://onyx.app/solutions/secure-ai), [7](https://docs.onyx.app/changelog)) |
| **Zylon** (PrivateGPT) | Sí, incluso sin internet | Modelos locales incluidos | Todo en un paquete (modelos, vectores, GPU); SharePoint y LDAP; sectores regulados | Certificaciones declaradas por ellos mismos [mkt] ([8](https://www.zylon.ai/platform/overview)) |
| **Mistral Le Chat Enterprise** | Edición autoalojada | Sobre todo Mistral | Agentes sin código; conectores que respetan los permisos | Se está renombrando a «Vibe»; el alcance actual no está claro [conf.] ([9](https://help.mistral.ai/en/articles/347541-is-le-chat-enterprise-only-saas-or-can-i-deploy-it-on-my-own-infrastructure)) |
| **Cohere North** | Sí, incluso sin internet; «desde 2 GPU» [mkt] | Cohere | Políticas de autonomía por agente; auditoría de lo generado; crea tablas y documentos | Atado a sus modelos ([10](https://techcrunch.com/2025/08/06/coheres-new-ai-agent-platform-north-promises-to-keep-enterprise-data-secure/)) |
| **ChatGPT Enterprise** | No | OpenAI | Proyectos compartidos con memoria; roles a medida por grupo; Compliance API; el modo agente muestra sus pasos y pide confirmación | Solo en la nube; las acciones del agente no quedan en los registros ([11](https://openai.com/index/more-ways-to-work-with-your-team), [12](https://help.openai.com/en/articles/11752874-chatgpt-agent)) |
| **Claude Enterprise** | No | Anthropic | Projects, Artifacts y Skills; SCIM y roles por grupo; Compliance API; **topes de gasto por organización y por usuario**; claves de cifrado del cliente | Solo en la nube ([13](https://claude.com/solutions/enterprise), [14](https://claude.com/resources/tutorials/claude-enterprise-administrator-guide)) |
| **Microsoft 365 Copilot / Studio / Agent 365** | No | OpenAI y Anthropic (si el admin lo habilita) | Researcher con citas; Notebooks; inventario de agentes y **aprobación antes de publicar**; Purview; página de «IA no autorizada» (Shadow AI) | Atado a M365 E5/E7; la gobernanza está repartida entre varias consolas ([15](https://learn.microsoft.com/microsoft-agent-365/admin/agent-365-overview), [16](https://www.microsoft.com/power-platform/blog/it-pro/security-and-governance-for-agents/)) |
| **Glean** | Nube de un solo cliente; on-prem con Dell desde 2025 | Varios | Búsqueda que respeta permisos; galería de agentes; servidor MCP | Caro; el on-prem es reciente ([17](https://www.businesswire.com/news/home/20250520211371/en)) |
| **Dust** | No | Varios | **Spaces**: un agente solo lo usa quien pertenece a todos los Spaces de los que toma datos; grupos por SCIM | No se instala on-prem ([18](https://docs.dust.tt/docs/access-controls-and-permissions)) |
| **Langdock** | Sí (Helm), desde 5.000 puestos [mkt] | Más de 30 modelos, con claves propias | Asistentes con conocimiento propio; API unificada | El on-prem solo para clientes enormes ([19](https://langdock.com/enterprise)) |
| **h2oGPTe** | Sí, sin internet (caso NIH, 8.000 empleados) | Varios | **Datos personales tachados al subir documentos, en la entrada y en la salida**, con opciones predefinidas; Llama Guard | Interfaz técnica ([20](https://docs.h2o.ai/enterprise-h2ogpte/guide/collections/pii-sanitization), [21](https://h2o.ai/case-studies/nih/)) |
| **Gemini Enterprise** (antes Agentspace) | No | Google | Galería «De Google / De tu empresa / Tus agentes»; compartir con aprobación del admin; Agent Designer sin código | Solo en la nube ([22](https://cloud.google.com/gemini/enterprise/docs/agents-gallery)) |
| **TypingMind Teams** | Sí | Cualquiera | Prompts compartidos; instrucción de sistema oculta; **límites por usuario, modelo y agente**; informes de uso por correo | Producto pequeño; condiciones por plan confusas ([23](https://custom.typingmind.com/features/self-host)) |
| **Msty Studio Enterprise** | Escritorio y almacenamiento S3 propio | Locales y en la nube | Knowledge Stacks y Personas compartidas; el admin limita proveedores y modelos por equipo | Centrado en el escritorio ([24](https://msty.ai/blog/msty-studio-enterprise-plan-announcement)) |
| **Writer** | No | Palmyra | Revisión central de agentes antes de publicarlos; guardarraíles | Solo en la nube; guardarraíles iguales para toda la organización ([25](https://support.writer.com/article/312-guardrails)) |
| **Kore.ai AI for Work** | Parcial [conf.] | Varios | Mercado de agentes por departamento (RR. HH., TI) | El on-prem de este producto no está confirmado |

## 2. Las mejores funciones para copiar

**A. Fácil de usar y que se entienda qué hace la IA**
1. **Citas numeradas que abren el pasaje original** (Open WebUI, Glean, Researcher, h2oGPTe). El empleado sin perfil técnico confía si puede comprobar de dónde sale la respuesta.
2. **Pasos visibles, con pausa y confirmación antes de actuar** (modo agente de ChatGPT, Researcher). Ver «buscando en… / leyendo…» quita miedo, y una acción importante nunca ocurre sin que la persona lo sepa.
3. **Galería de asistentes en tres bloques: oficial, de mi departamento, míos** (Gemini, Copilot, Kore). Encaja con una sola entrada más la opción de fijar un agente.
4. **Biblioteca de prompts e inicios de conversación por departamento** (Open WebUI con `/`, TypingMind, Researcher). Mucha gente no sabe qué pedir.
5. **Instrucción de sistema oculta por asistente** (TypingMind). El tono y las reglas de la empresa se aplican sin que el usuario tenga que conocerlos.
6. **Memoria que se puede ver y borrar, y memoria por proyecto** (ChatGPT Projects, Open WebUI). Da control y evita que se mezcle el contexto de dos departamentos.
7. **Documentos que se crean y se exportan** (Artifacts de Claude, North). El oficinista quiere un Word o un Excel, no texto suelto.

**B. Conocimiento, carpetas y búsqueda en documentos (RAG)**
8. **Proyectos o carpetas compartidos, con instrucciones y archivos propios** (Claude Projects, ChatGPT Projects, Msty Stacks). Es la unidad natural de un departamento.
9. **Copiar los permisos de la fuente original** (Onyx, Glean, Mistral). Si en SharePoint alguien pierde el acceso, la IA tampoco se lo muestra.
10. **El agente hereda la intersección de los permisos de sus fuentes** (Dust Spaces). Evita fugas entre departamentos.

**C. Configuración on-prem por la empresa**
11. **Lista de modelos aprobados y acceso a modelos por grupo** (Open WebUI, Msty, LibreChat). Por ejemplo, Legal solo con el modelo local.
12. **Límites y saldo por usuario, modelo y agente** (LibreChat, TypingMind, topes de Claude). Es la base de los presupuestos.
13. **SSO, SCIM, grupos traídos del directorio y roles a medida** (Open WebUI, Dust, Claude, ChatGPT). Imprescindible con cientos de personas.
14. **Datos personales tachados en tres puntos (subida, entrada, salida) con opciones predefinidas** (h2oGPTe). El admin elige entre unas pocas opciones sin tener que configurar nada técnico.
15. **Permisos de herramientas MCP por rol: usar, crear, compartir** (LibreChat). Así se gobiernan los conectores.
16. **Marca blanca e instalación sin internet** (Open WebUI Enterprise, Zylon, h2oGPTe). Necesario para venta on-prem.

**D. Gobierno y auditoría**
17. **Aprobación antes de publicar un agente para otros, e inventario de agentes** (Copilot Studio, Writer, Gemini). Evita que los agentes se multipliquen sin control.
18. **API de cumplimiento que exporta conversaciones, archivos y actividad** (ChatGPT, Claude). Para auditoría legal.
19. **Panel de adopción e informes periódicos** (TypingMind, Claude Analytics API). Sirve a dirección para justificar la inversión.

## 3. Huecos que nadie cubre bien y que podríamos ocupar

1. **Un árbol de departamentos de verdad.** Todos usan grupos planos (Dust tiene un máximo de 500 Spaces; Open WebUI solo suma permisos). Nadie hace que reglas, modelos y presupuestos bajen por el árbol con «el más estricto gana».
2. **Presupuestos con aprobación del excedente.** Lo que existe son topes por usuario que cortan el servicio (Claude, LibreChat). Nadie ofrece «avisar / pedir aprobación / detener» por departamento.
3. **Aprobaciones dentro del flujo del empleado.** Copilot y Writer aprueban agentes, no acciones concretas. El modo agente de ChatGPT pide confirmación, pero esa confirmación no queda en los registros.
4. **Una auditoría que un no técnico entienda.** Ni ChatGPT ni Microsoft registran los pasos del agente en lenguaje claro. Podemos ofrecer un registro legible de «qué hizo, con qué fuentes, quién lo aprobó» para empleado, líder y dirección.
5. **On-prem completo para el corporativo medio-grande.** Langdock pide 5.000 puestos, Glean necesita hardware Dell y North/Le Chat están atados a sus propios modelos. Los open source (Open WebUI, LibreChat) son flexibles pero técnicos y sin presupuestos ni aprobaciones. Nadie junta «cualquier modelo + sin internet + interfaz para oficinistas + gobierno por árbol».
6. **Registrar y gobernar agentes de otras plataformas desde fuera de Microsoft.** Agent 365 lo hace, pero solo dentro de M365 E7.
7. **Transparencia por defecto pensada para no técnicos.** Decir siempre qué agente respondió, con qué modelo (local o externo) y con qué documentos, en lenguaje sencillo. Hoy suele estar escondido o reservado al admin.