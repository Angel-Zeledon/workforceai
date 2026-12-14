# Revisión competitiva 2026-12 (13 dic): on-premise soberano y lo que sigue para ser el más completo

**Marco de negocio (aclaración del dueño, 13 dic):** vendemos la plataforma **on-premise con licencia, no por suscripción**. Cada empresa usa **sus propias llaves de modelo** (OpenAI, Anthropic, Azure…) **o un modelo local**. Competimos por ser **la plataforma on-premise más completa**, no contra las suscripciones de Claude, ChatGPT o Copilot. Por eso el informe se centra en: qué exige un comprador on-premise, qué hace ganar a una plataforma on-premise (licencia, dimensionamiento, actualizaciones sin conexión, soporte y socios, certificaciones, experiencia del administrador de TI del cliente) y las brechas de funciones. Consecuencia: el modelo local y las GPU son una **opción** (datos que no pueden salir), no un requisito; las llaves propias del cliente (BYOK de modelo, `provider_credentials` en `providers.py`) son el camino por defecto y deben funcionar bien detrás de proxy y de regiones/endpoints privados (p. ej. Azure OpenAI, Bedrock).

Pregunta del dueño: «¿no hay nada que podamos seguir mejorando para ser mejores que la competencia? que las personas en vez de usar suscripción me tengan on-premise y sea el más completo de todos».

Método: lectura de `CLAUDE.md`, de la revisión anterior (`docs/competitive-review-2026-12-no-tecnicos.md`), de `docs/compliance/gaps.md` y de `docs/architecture/enterprise-and-ecosystem-roadmap.md`; revisión rápida del repositorio con `grep`/`ls`; búsquedas web (13 dic 2026). Las etiquetas son: **[vendor]** = lo dice la propia empresa o prensa que repite su anuncio; **[tercero]** = comparativa de terceros, a menudo con interés comercial; **[no verificado]** = una sola fuente débil o sin fuente. **No se leyó ninguna página completa**: todo lo web viene de resúmenes de resultados de búsqueda, así que antes de citar una cifra a un cliente hay que abrir la fuente oficial. Los precios y plazos son orientativos.

Limitación importante: la **edición on-premise en construcción no está en esta rama (`main`)** ni hay un documento de diseño en `docs/`; no la pude revisar. La sección 4 dice qué debe cubrir; la columna «¿La cubre?» se marca con lo que existe hoy en `main` y debe confirmarse contra la rama real.

---

## 1. Resumen ejecutivo

**Lectura con el marco del dueño:** los competidores directos son Cohere North, Mistral autoalojado, IBM watsonx Orchestrate, Glean cloud-prem, Aleph Alpha, H2O.ai, Dataiku y Writer. Casi todos venden licencia o contrato anual, pero **ninguno es una oficina de agentes por departamento para no técnicos**. Para ganar en on-premise con licencia y llaves propias, lo decisivo es: (1) instalar y actualizar fácil y verificable, también sin conexión; (2) que el administrador de TI del cliente opere sin nosotros (consola de salud, copias, alertas, diagnóstico); (3) que la **llave de modelo del cliente** (OpenAI, Anthropic, Azure, Bedrock) funcione con su política, topes y proxy, y que el modelo local sea una opción probada y dimensionada; (4) licencia clara y que no corte el servicio al vencer; (5) soporte, informe SOC 2/ISO y socios integradores. Los puntos 6 a 8 de abajo se leen con esto.

1. **On-premise ya no es diferenciador por sí solo: es requisito de entrada.** Cohere North (instalación on-prem, VPC o aislada de internet, desde 2 GPU [vendor]; North 2 anunciado el 5 oct 2026 [vendor]), Mistral (Le Chat Enterprise y AI Studio autoalojados, venta por oferta privada [vendor]), IBM watsonx Orchestrate (on-prem sobre OpenShift e IBM Software Hub [doc IBM]), Aleph Alpha PhariaAI, Google (Gemini en Distributed Cloud aislado, Gemini 3.5 Flash GA en oct 2026 [prensa]), Microsoft (Azure Local desconectado y Foundry Local GA, feb y dic 2026 [vendor]) y H2O.ai ya lo venden. Microsoft Copilot en sí sigue siendo nube. Lo que **sí** nos puede diferenciar es hacerlo **para no técnicos, con departamentos y subdepartamentos y trazabilidad de punta a punta**, algo que los kits on-prem de la competencia (orientados a ingeniería de datos o a OpenShift) no hacen.
2. **Nuestra base técnica ayuda**: ya hay proveedor de modelo «custom» compatible con OpenAI para servidores locales (`agent-runtime/app/providers.py`), política de proveedores permitidos por organización, BYOK, residencia, retención cero, SIEM, exportación de evidencia firmada (`server ctl evidence-export`), SSO/SCIM y exportación por persona. Lo que **falta** para on-prem real es todo lo que rodea al código: Helm/alta disponibilidad, paquete de instalación fuera de línea y firmado, catálogo de modelos locales con guía de GPU, licencia sin conexión, copias PITR, soporte y certificaciones (el propio roadmap ya lo decía: `enterprise-and-ecosystem-roadmap.md` filas 116-117 y 131).
3. **Licencia, no suscripción** (decisión del dueño): los competidores mezclan licencia por plazo (IBM: suscripción anual on-prem, cifra de ~630 mil USD en un listado de AWS Marketplace, posiblemente desactualizada [vendor]) con licencia por GPU (NVIDIA AI Enterprise) y ofertas privadas (Mistral). Propuesta: **licencia anual por plazo, dimensionada por departamentos y personas**, con opción perpetua + mantenimiento anual, archivo de licencia firmado que funcione sin conexión. Encaja con la regla de que «el comprador es la empresa».
4. **El mayor riesgo no es el producto: es la credibilidad de soporte**. Hoy somos un nodo, copia manual, sin SOC 2/ISO (G-05, G-10, G-21 en `gaps.md`). Un banco o gobierno no instala software on-prem de un proveedor sin informe, SLA y soporte. Cohere ya muestra SOC 2 Tipo II, ISO 27001 e ISO 42001 [vendor].
5. **Fuera del on-premise, las brechas más valiosas** (frente a Copilot Studio, Gemini Enterprise, Agentforce, ChatGPT Enterprise): constructor de agentes por el propio empleado con aprobación del administrador, lienzo visual de flujos, pruebas automáticas de ataques (red-teaming) y guardarraíles, migración de GPTs/agentes ajenos, generación de documentos por lote, agentes de voz y capa semántica para datos de la empresa.
6. **Ventana de oportunidad fechada**: OpenAI retira los GPTs personalizados en espacios Enterprise (planeado 11 dic 2026 según sus notas de versión [vendor]); ya pasó la fecha. Un importador de GPTs/instrucciones/prompts a agentes de departamento es una promesa comercial inmediata para on-prem.
7. **Cosas que NO conviene hacer** (reglas de `CLAUDE.md`): modo «solo yo», plantillas para autónomos, y marketplace abierto de terceros con comisión antes de tener firma, sandbox y moderación (el propio roadmap lo pospone). Nota: `CLAUDE.md` dice que Slack y Gmail «siguen fuera», pero el encargo incluye canales Slack y Gmail ya hechos; conviene que el dueño actualice esa línea para evitar contradicciones.
8. **Recomendación**: orden de trabajo: (a) paquete on-prem verificable (Helm, fuera de línea, firmado, licencia, HA, PITR); (b) catálogo de modelos locales + guía y calculadora de GPU + pila local completa (embeddings, reranker, OCR, voz); (c) paquete de confianza (SOC 2 Tipo I, pentest, SLA, soporte); (d) canal de socios e integradores con hardware de referencia; (e) las funciones de producto de la sección 3.

---

## 2. Tabla priorizada (top 30)

Prioridad: **P1** = impacto alto y esfuerzo bajo/medio (hacer ya); **P2** = impacto alto, esfuerzo alto (planificar); **P3** = impacto medio; **P4** = vigilar. Esfuerzo: B (días), M (semanas), A (meses o proceso externo). Regla = ¿encaja con `CLAUDE.md`? (Sí / Condicional).

| # | Brecha | Quién la tiene | ¿La tenemos? | Prio. | Esf. | Regla |
|---|---|---|---|---|---|---|
| 1 | Instalador Kubernetes/Helm con alta disponibilidad, actualización con retroceso | Cohere, IBM (OpenShift), Mistral, Glean (cloud-prem) | Parcial: Compose de un nodo (`deploy/vps/docker-compose.yml`); sin Helm ni HA | P1 | A | Sí |
| 2 | Paquete de instalación fuera de línea: imágenes y modelos firmados, SBOM, sumas de control, sin «llamar a casa» | Cohere (aislado), Google GDC aislado, H2O.ai, Azure Local desconectado | No (`grep sbom/cosign` sin resultados útiles) | P1 | M | Sí |
| 3 | **Opcional**: catálogo de modelos locales + servidor (vLLM/NIM/Ollama) + guía y calculadora de GPU (solo para quien no use llaves propias) | Cohere (desde 2 GPU), NVIDIA NIM, Red Hat OpenShift AI, Writer (Palmyra autoalojado) | Parcial: proveedor `custom` (`providers.py`); precios locales no modelados (`pricing.go`) | P2 | M | Sí |
| 4 | Pila de IA local completa: embeddings, reranker, OCR, voz a texto y texto a voz, no solo el modelo de chat | Google GDC (búsqueda empresarial en aislado, vista previa), Aleph Alpha, H2O.ai | No documentado; `docindex/`, `pdftext/` dependen de servicios externos [verificar] | P2 | M | Sí |
| 5 | Modelo de licencia on-prem: plazo anual por departamentos y personas, opción perpetua con mantenimiento, licencia firmada sin conexión | IBM (suscripción anual), NVIDIA (por GPU), Mistral (oferta privada) | No (`billing/` es suscripción; `billing-onvo.md`) | P1 | M | Sí (decisión del dueño) |
| 6 | Informe SOC 2 / ISO 27001 / ISO 42001 del proveedor | Cohere, ChatGPT Ent., Writer, Anthropic | No: G-01…G-21 en `docs/compliance/gaps.md` (12 de prioridad A) | P2 | A | Sí |
| 7 | Soporte para on-prem: SLA por severidad, 24x7 en severidad 1, sesión de soporte remoto aprobada por el cliente, política de versiones N-1 | IBM, Mistral, Cohere (contratos) [no verificado el texto de cada SLA] | No (G-09 en `gaps.md`) | P1 | M | Sí |
| 8 | Copias con restauración a un punto (PITR), DR probado, RPO/RTO medidos | Estándar en todos | No: `pg_dump` manual, servidor único (G-10) | P1 | A | Sí |
| 9 | Hardware de referencia y canal de socios/integradores (Dell, Lenovo, NVIDIA, integradores locales) | Cohere con Dell AI Factory [vendor]; Azure Local con 10 socios [vendor]; Aleph Alpha con STACKIT/Schwarz [vendor] | No | P2 | A | Sí |
| 10 | Migración SaaS a on-prem y de vuelta (exportar la organización completa con permisos, archivos, memoria, trazas) | Microsoft: la transición conectado a desconectado aún pendiente, previsto 1T 2027 [prensa]; ninguno la hace fácil | Parcial: `tenantdata/` (por persona), `evidence-export` (evidencia) | P1 | M | Sí |
| 11 | Entrega sin conexión de actualizaciones: tuberías de aprobación del administrador antes de aplicar un modelo o agente nuevo | Recomendado por guías de terceros [tercero]: más rigor en aislado | Parcial: `agentchange/`, `evalcenter/`, ambientes | P2 | M | Sí |
| 12 | Llaves de modelo propias del cliente (OpenAI, Anthropic, Azure, Bedrock) con proxy, endpoints privados, topes y política; modelo local solo para datos sensibles, con respaldo | Aleph Alpha (inferencia híbrida) [vendor], Mistral (híbrido) | Parcial: `ALLOWED_PROVIDERS`, orden por rol (`providers.py`), `application/modelpolicy.go` | P1 | B-M | Sí |
| 13 | Constructor de agentes por el propio empleado (sin código) con aprobación del administrador antes de publicar | Gemini Enterprise Agent Designer (+ solicitud y aprobación TI), Copilot Studio, Agentforce Agent Studio | Parcial: `agentcatalog/`, `skills/`, `requestlib/`, `promotion/` [verificar interfaz para no técnicos] | P1 | M | Sí |
| 14 | Lienzo visual de flujos (arrastrar pasos, aprobaciones, condiciones) | Copilot Studio, Gemini Agent Designer («interfaz visual») [vendor], Dust | Parcial: `docs/architecture/workflow-visualization.md` y JSON de flujos; sin editor visual comprobado | P2 | A | Sí |
| 15 | Pruebas automáticas de ataques (inyección de instrucciones, fuga de datos, abuso de herramientas) y guardarraíles configurables | Microsoft (gobierno en Copilot Studio; red-teaming no verificado), Cohere (controles) [no verificado] | Parcial: `dataguard/`, `dlp/`, `sanitize/`, `evalcenter/`; sin batería de ataques ni informe | P1 | M | Sí |
| 16 | Registro central de agentes propios y ajenos con inventario, dueño y baja | Microsoft Agent 365 (~50 millones registrados desde mayo 2026 [vendor]), Agentforce registry | Sí/parcial: `extagents/`, `agentcatalog/`, `agentid/` | P3 | B | Sí |
| 17 | Importador desde ChatGPT (GPTs, instrucciones, proyectos) y desde Copilot Studio | Nadie visible; OpenAI retira GPTs (11 dic 2026 planeado [vendor]) | No (`grep migrat.*chatgpt` sin resultados) | P1 | M | Sí |
| 18 | Generación de documentos a escala (una plantilla × N registros: cartas, contratos, nóminas) con revisión por lote | Writer, Copilot/Office, Box | Parcial: `doctemplate/`, `officetemplates/`, `fileplace/` (pptx) | P2 | M | Sí |
| 19 | Agentes de voz multilingües (atención telefónica y mesa de ayuda) y conversación por voz en el chat | ChatGPT (voz), Twilio/otros; Gemini [no verificado en esta sesión] | Parcial: dictado solo en automatizaciones (`VoiceDictation.tsx`); sin telefonía ni TTS | P3 | A | Condicional: solo canales de empresa (`contelec/` existe) |
| 20 | Capa semántica y analítica sobre datos de la empresa (preguntas a BI/almacén con métricas aprobadas) | ChatGPT (complemento Data, sept 2026), Dataiku (LLM Mesh), Gemini | Parcial: `docs/architecture/database-sources.md`, `artifacts/calc.go`, `sandbox/` | P2 | A | Sí (la fuente es base de datos de la empresa) |
| 21 | Grafo de conocimiento de la empresa (personas, proyectos, clientes, documentos) | Glean [no verificado en esta sesión], Microsoft Graph | No (solo menciones en docs) | P3 | A | Sí |
| 22 | Personalización con datos privados (ajuste fino ligero o adaptadores) con evaluación antes y después | Cohere, Mistral, IBM, H2O.ai, Dataiku [vendor, no verificado por vendor en esta sesión] | No (`grep fine.tun` sin resultados) | P3 | A | Sí; solo on-prem y con aprobación de Cumplimiento |
| 23 | Optimización de costos: enrutar por tarea al modelo más barato que pase la evaluación, caché de instrucciones, informe de uso de GPU | Cohere North 2 (controles de costo para administradores [vendor]), Copilot Studio (créditos) | Parcial: `application/modelpolicy.go`, `model_prices.json`, `budgetcaps/`, `chargeback/`; no mide GPU propia | P2 | M | Sí (topes: avisar, pedir aprobación, detener) |
| 24 | Medición y devolución de costos on-prem (cargar a cada departamento el GPU y el almacenamiento) | Dataiku, IBM Software Hub | Parcial: `chargeback/`, `billing/`, `personquota/` | P2 | B-M | Sí |
| 25 | Galería interna de agentes con aprobación y, después, catálogo de socios firmado | Gemini Agent Gallery y Marketplace (Accenture, Atlassian, Salesforce, ServiceNow, Workday [vendor]), Agentforce | Parcial: `agentcatalog/`, `catalog/`; sin catálogo de socios ni firma | P3 | M-A | Condicional: interno sí; externo con comisión después |
| 26 | Interoperabilidad: agentes de otras plataformas por A2A y MCP, y exponer los nuestros | Microsoft (MCP en Agent 365), Google (A2A), Salesforce | Sí: `extagents/a2a.go`, MCP propio | P3 | B | Sí |
| 27 | Material de gestión del cambio para on-prem (guía para TI, campeones, comunicados, formación por rol) | Microsoft (guía de campeón), Writer | Parcial: `academy/`, `rollout/`, `rewards/` | P2 | B-M | Sí |
| 28 | Operación para administradores de TI del cliente: consola de salud, métricas Prometheus, alertas, diagnóstico sin datos del cliente | IBM Software Hub, Red Hat OpenShift AI, NVIDIA | Parcial: `status/`, `slo/`, `siem/`, `infrastructure/` | P1 | M | Sí |
| 29 | Certificaciones de sector público y soberanía (FedRAMP, ENS, ISO 27017/27018, esquemas nacionales) | Google GDC aislado y Microsoft Sovereign Cloud (público); Cohere con Carahsoft para sector público [vendor] | No | P4 | A | Sí, según clientes reales [no verificado qué exige cada país] |
| 30 | Agentes que operan aplicaciones sin API (uso de pantalla / RPA) bajo aprobación | Copilot y ChatGPT (agentes con navegador) [no verificado en esta sesión] | No (`webtool/` es lectura) | P4 | A | Condicional: riesgo alto; solo con aprobación y clase de riesgo |

---

## 3. Detalle por brecha (las que más importan)

### 3.1 On-premise: lo que vende la competencia

| Proveedor | Qué ofrece | Fuente | Nota |
|---|---|---|---|
| Cohere North / North 2 | Instalación on-prem, nube privada, VPC o aislada; desde 2 GPU; memoria entre sesiones, orquestación rediseñada y topes de costo (oct 2026); SOC 2 Tipo II, ISO 27001, ISO 42001; Dell AI Factory; Carahsoft para sector público | [TechCrunch](https://techcrunch.com/2025/08/06/coheres-new-ai-agent-platform-north-promises-to-keep-enterprise-data-secure/), [HPCwire](https://www.hpcwire.com/bigdatawire/this-just-in/cohere-introduces-north-2-with-expanded-enterprise-ai-agent-capabilities/), [Cohere privado](https://cohere.com/private-deployments) | [vendor] |
| Mistral | Le Chat Enterprise: nube dedicada, sin servidor o **autoalojado**; AI Studio: sin servidor, dedicado o autoalojado en VPC/on-prem; listado en AWS Marketplace solo por oferta privada | [Ayuda Mistral](https://help.mistral.ai/en/articles/316359-is-le-chat-enterprise-only-available-as-a-saas-or-can-it-be-deployed-on-my-own-infrastructure), [Docs AI Studio](https://docs.mistral.ai/deployment/ai-studio) | No hallé hardware ni precios |
| IBM watsonx Orchestrate | On-prem sobre IBM Software Hub y Red Hat OpenShift (4.14-4.20 con Orchestrate 5.3.x); el kit de desarrollo debe coincidir con la versión del Hub | [Docs IBM](https://developer.watson-orchestrate.ibm.com/environment/onprem_compatibility) | Precio anual ~630 mil USD en un listado, posiblemente antiguo |
| Aleph Alpha PhariaAI | SaaS o en el centro de datos del cliente, inferencia híbrida, STACKIT/Schwarz Digits | [Aleph Alpha](https://aleph-alpha.com/phariaai), [heise](https://heise.de/-10399088) | **[no verificado]** una fuente débil dice que Cohere lo adquiriría (abr 2026) |
| Glean | Alojado por Glean o «alojado por el cliente» (cloud-prem) en GCP, conectores on-prem por VPN/VPC; arquitectura con Dell para aislados | [Docs Glean](https://docs.glean.com/get-started/prepare/about-deployment) | Aislado: **[no verificado]**; un tercero con interés dice que no es autoalojamiento real |
| Google Distributed Cloud | Gemini en GDC aislado (GA ago 2025), Gemini 3.5 Flash GA (30 oct 2026, prensa), búsqueda empresarial en vista previa, HGX B300 | [Google](https://cloud.google.com/blog/products/ai-machine-learning/run-gemini-and-ai-on-prem-with-google-distributed-cloud) | Despliegue por fases por país |
| Microsoft | Azure Local desconectado (feb 2026), Microsoft 365 Local desconectado, Foundry Local GA en Azure Local (Ignite 2026); servicio de agentes pendiente (1T 2027 según InfoQ). **Copilot como tal no es on-prem** | [Microsoft](https://blogs.microsoft.com/blog/2026/02/24/microsoft-sovereign-cloud-adds-governance-productivity-and-support-for-large-ai-models-securely-running-even-when-completely-disconnected/), [InfoQ](https://infoq.com/news/2026/12/azure-local-sovereign-ignite/) | Fechas inconsistentes en los resultados |
| NVIDIA AI Enterprise + Red Hat OpenShift AI | Licencia **por GPU** (cada GPU que ejecute el software); NIM por clave NGC; operadores de GPU, red y NIM | [NVIDIA licencias](https://docs.nvidia.com/ai-enterprise/planning-resource/licensing-guide/latest/licensing.html), [Red Hat NIM](https://redhat.com/en/about/press-releases/red-hat-unveils-nvidia-nim-integration-red-hat-openshift-ai) | No hallé tabla de dimensionamiento ni precios 2026 |
| Writer | Palmyra autoalojado en centro de datos del cliente o su nube | [Writer](https://writer.com/blog/palmyra/) | Fecha de la nota desconocida; aislado: no confirmado |
| Dataiku | LLM Mesh sobre despliegue privado/VPC; es capa de gobierno sobre modelos, no trae el modelo | [Dataiku](https://www.dataiku.com/product/key-capabilities/llm-mesh) | Aislado: no confirmado |
| H2O.ai h2oGPTe | Posicionado para aislado (NIH como caso) | [PremAI](https://www.premai.io/blog/air-gapped-ai-solutions-7-platforms-for-disconnected-enterprise-deployment-2026/) | [tercero] |

**Dónde ganamos**: ninguno de estos es un producto de oficina corporativa por departamentos y subdepartamentos con árbol de reglas, aprobaciones, separación de funciones, clases de riesgo y trazabilidad para no técnicos. Cohere North y Glean son lo más cercano; IBM y NVIDIA son plataformas de ingeniería. El mensaje: «la plataforma de agentes de tu empresa, dentro de tu centro de datos, lista para cada departamento».

**Dónde perdemos hoy**: certificaciones, soporte, instalador, modelos locales empaquetados, hardware de referencia y canal.

### 3.2 Funciones de producto que la competencia ya publica

- **Constructor sin código por el empleado (#13)**. Gemini Enterprise: Agent Designer, el empleado solicita y TI aprueba o rechaza el despliegue; galería con «hechos por Google / de tu organización / tuyos» ([Google](https://docs.cloud.google.com/gemini/enterprise/docs/agent-gallery)). Copilot Studio y Agentforce Agent Studio también ([MarkTechPost](https://www.marktechpost.com/2026/05/19/best-enterprise-level-agentic-ai-platforms-for-2026/), [tercero]). Para nosotros el diferenciador es que el agente nace dentro de un departamento y hereda reglas del árbol; la aprobación ya la tenemos (`approvalprofiles/`, `promotion/`). Falta confirmar que un no técnico lo construya con formulario guiado (`requestlib/`, `skills/`).
- **Registro de agentes (#16)**. Microsoft Agent 365: registro en el centro de administración, acciones de gobierno, servidores MCP propios sometidos a revisión del administrador ([Microsoft](https://techcommunity.microsoft.com/blog/agent-365-blog/whats-new-in-agent-365---september-2026/4560803)). Lo tenemos en esencia; falta presentarlo como «inventario de todos los agentes» en lenguaje de dirección.
- **Evaluación y red-teaming (#15)**. Copilot Studio añade evaluación con triaje y remediación (plan 2026 ola 1, [Microsoft Learn](https://learn.microsoft.com/microsoft-copilot-studio/guidance/whats-new)). Tenemos `evalcenter/` y DLP; **no** tenemos una batería de ataques con puntuación y reporte exportable, que es lo que pide un CISO en on-prem. Es P1 porque con modelo local la seguridad del modelo es responsabilidad nuestra.
- **Migración (#17)**. ChatGPT Enterprise cierra la creación de GPTs (22 sept migración, 26 oct fin de nuevos, 11 dic retiro estándar, FedRAMP exento) ([OpenAI](https://help.openai.com/en/articles/10128477-chatgpt-enterprise-edu-release-notes)) [vendor, planeado]. Importador: instrucciones, archivos de conocimiento y acciones a agente del departamento, con revisión humana.
- **Generación de documentos por lote (#18)**, **voz (#19)**, **analítica (#20)**: ver tabla. ChatGPT publica un complemento «Data» para analizar datos conectados y tareas programadas por webhook ([OpenAI](https://help.openai.com/en/articles/10128477-chatgpt-enterprise-edu-release-notes)).
- **Grafo, personalización, optimización (#21-23)**: no encontré en esta sesión fuentes primarias para Glean/grafo ni para ajuste fino por vendor: **[no verificado]**. Con on-prem, el ajuste fino se vuelve vendible («tus datos nunca salen»), pero antes se debe tener evaluación (`evalcenter/`) para demostrar mejora y un proceso de baja del modelo (G-20).
- **Marketplace (#25)**: Google ya lo tiene con socios. Para nosotros, primero galería interna y plantillas por departamento (13 completos); el catálogo de terceros exige firma, sandbox y moderación (`enterprise-and-ecosystem-roadmap.md` fila 199).

### 3.3 Qué NO hacer aunque lo anuncien

- No ofrecer «modo personal» on-prem para equipos pequeños (regla del producto).
- No prometer FedRAMP/ENS antes de tener SOC 2/ISO propios y clientes que lo pidan.
- No copiar modelos de licencia por GPU con el cliente: el cliente paga por departamento y persona; el GPU lo compra él.
- No incluir modelos con licencias que impidan uso comercial o redistribución en el paquete: cada modelo del catálogo necesita su licencia revisada (ver 4).
- No habilitar ajuste fino ni agentes que operan pantallas sin aprobación y clase de riesgo.

---

## 4. Requisitos que exige el comprador on-prem y cobertura

Fuentes: las guías de compra y listas de 30 puntos de terceros ([LLM Configurator](https://llmconfigurator.com/en/enterprise/ai-vendor-evaluation-checklist), [The New Stack](https://thenewstack.io/deploying-ai-in-air-gapped-environments-what-it-really-takes), [TrueFoundry](https://truefoundry.com/blog/air-gapped-ai-deploying-enterprise-llms-in-highly-regulated-industries)) [tercero, con interés comercial] y lo que publican los proveedores. «Hoy en `main`» = lo que encontré en el repositorio; **la rama de la edición on-prem puede ya cubrir más: confirmar**.

| Requisito del comprador | Hoy en `main` | ¿La edición on-prem en construcción lo cubre? |
|---|---|---|
| **Dimensionamiento GPU**: tabla por número de usuarios simultáneos y modelo; mínimo viable (Cohere publica «desde 2 GPU») | No | Confirmar; entregar calculadora y tres perfiles (piloto, departamento, corporativo) |
| **Catálogo de modelos** con licencias, tamaños, idiomas (es/en/pt), cuantizaciones y evaluación propia; modelo de chat, de embeddings, reranker, OCR, voz | Parcial: `custom` compatible con OpenAI | Confirmar; no cobrar 0 en `pricing.go` sin medir GPU |
| **Actualizaciones sin conexión**: paquete firmado, sumas de control, SBOM de software **y de modelos**, notas de versión, retroceso, ventanas mensuales o trimestrales | No | Confirmar; exigir firma y verificación en el instalador |
| **Sin «llamar a casa»**: telemetría desactivable, lista de salidas de red documentada, comprobación automática | Parcial: proveedores controlados por política; sin lista de salidas | Confirmar y publicar |
| **Licencia**: plazo o perpetua + mantenimiento; archivo firmado sin conexión; qué pasa al vencer (solo lectura, no corte, por la regla de no cortar el servicio) | No | Confirmar; definir con el dueño |
| **Soporte y SLA**: severidades, 24x7, tiempo de respuesta, soporte remoto aprobado por el cliente, versión N-1 | No (G-09) | No es código: proceso y contratos |
| **Certificaciones**: SOC 2, ISO 27001/42001 del proveedor; guía de endurecimiento; informe de pentest; FedRAMP/ENS si hay cliente público | No (`gaps.md`) | No lo cubre la edición; es otro frente |
| **Hardware / appliance** y socios (Dell AI Factory con Cohere; Azure Local con socios) | No | Definir 1-2 configuraciones de referencia |
| **Identidad**: SSO, SCIM, revisión de accesos con el IdP del cliente | Sí (`sso/`, `scim/`, `accessreview/`) | Verificar que funcione con AD/Keycloak locales sin internet |
| **Claves y datos**: BYOK/HSM del cliente, cifrado de respaldos, residencia | Parcial (BYOK no cubre todo, G-15) | Confirmar |
| **Observabilidad y auditoría** hacia el SIEM del cliente | Sí (`siem/`, `audit/`) | Confirmar sink continuo (G-08 lo daba pendiente) |
| **Alta disponibilidad, copia con PITR, recuperación probada** | No (nodo único, G-10) | Confirmar: es la brecha técnica mayor |
| **Conectores**: SharePoint/OneDrive y Drive solo si hay salida; alternativas on-prem (SharePoint Server, recursos compartidos, bases de datos y MCP propio) | Parcial | Verificar degradación elegante: sin internet, solo conectores internos |
| **Aprobación de cambios de modelo y agente** más estricta en aislado | Parcial (`agentchange/`, `evalcenter/`) | Reglas por defecto más estrictas |
| **Pila local para archivos**: OCR, extracción de PDF, vista previa de Office sin servicios externos | Parcial | Verificar dependencias |
| **Medición y devolución de costos** por departamento | Parcial (`chargeback/`) | Medir GPU y almacenamiento |
| **Migración desde/hacia nuestra nube** | Parcial | Confirmar |

---

## 5. Hoja de ruta sugerida (sin fechas)

1. **Fundamentos de instalación**: #1, #2, #5, #8, #28 (Helm, fuera de línea y firmado, licencia, PITR, consola de salud). Sin esto no hay edición.
2. **Modelos locales**: #3, #4, #12, #23, #24 (catálogo, calculadora, pila local, política híbrida, medición).
3. **Confianza**: #6, #7, #15 (SOC 2 Tipo I, soporte, pruebas de ataques con informe exportable).
4. **Salida al mercado**: #9, #10, #17, #27 (socios, migración SaaS↔on-prem, importador de GPTs, material de cambio).
5. **Producto**: #13, #14, #18, #20 y luego #19, #21, #22, #25.

## 6. Fuentes

- Cohere: https://techcrunch.com/2025/08/06/coheres-new-ai-agent-platform-north-promises-to-keep-enterprise-data-secure/ · https://www.hpcwire.com/bigdatawire/this-just-in/cohere-introduces-north-2-with-expanded-enterprise-ai-agent-capabilities/ · https://cohere.com/private-deployments · https://www.hpcwire.com/aiwire/2026/07/30/cohere-and-carahsoft-partner-to-bring-secure-sovereign-ai-deployment-solutions-to-public-sector/
- Mistral: https://docs.mistral.ai/deployment/ai-studio · https://help.mistral.ai/en/articles/316359-is-le-chat-enterprise-only-available-as-a-saas-or-can-it-be-deployed-on-my-own-infrastructure · https://aws.amazon.com/marketplace/pp/prodview-mgkrrnfin7ksy
- IBM: https://developer.watson-orchestrate.ibm.com/environment/onprem_compatibility · https://www.ibm.com/docs/en/SSAVQO/on_prem/operator_versioning.html · https://www.ibm.com/products/watsonx-orchestrate/pricing
- Aleph Alpha: https://aleph-alpha.com/phariaai · https://heise.de/-10399088
- Glean: https://docs.glean.com/get-started/prepare/about-deployment · https://onyx.app/insights/glean-alternatives
- Google: https://cloud.google.com/blog/products/ai-machine-learning/run-gemini-and-ai-on-prem-with-google-distributed-cloud · https://cloud.google.com/blog/topics/hybrid-cloud/google-distributed-cloud-at-next26 · https://docs.cloud.google.com/gemini/enterprise/docs/agent-gallery
- Microsoft: https://blogs.microsoft.com/blog/2026/02/24/microsoft-sovereign-cloud-adds-governance-productivity-and-support-for-large-ai-models-securely-running-even-when-completely-disconnected/ · https://infoq.com/news/2026/12/azure-local-sovereign-ignite/ · https://techcommunity.microsoft.com/blog/agent-365-blog/whats-new-in-agent-365---september-2026/4560803 · https://learn.microsoft.com/microsoft-copilot-studio/guidance/whats-new
- NVIDIA / Red Hat: https://docs.nvidia.com/ai-enterprise/planning-resource/licensing-guide/latest/licensing.html · https://redhat.com/en/about/press-releases/red-hat-unveils-nvidia-nim-integration-red-hat-openshift-ai
- Writer, Dataiku, H2O.ai: https://writer.com/blog/palmyra/ · https://www.dataiku.com/product/key-capabilities/llm-mesh · https://www.premai.io/blog/air-gapped-ai-solutions-7-platforms-for-disconnected-enterprise-deployment-2026/
- OpenAI: https://help.openai.com/en/articles/10128477-chatgpt-enterprise-edu-release-notes
- Listas de compra on-prem (terceros): https://llmconfigurator.com/en/enterprise/ai-vendor-evaluation-checklist · https://thenewstack.io/deploying-ai-in-air-gapped-environments-what-it-really-takes · https://truefoundry.com/blog/air-gapped-ai-deploying-enterprise-llms-in-highly-regulated-industries
- Comparativas de agentes (terceros): https://www.marktechpost.com/2026/05/19/best-enterprise-level-agentic-ai-platforms-for-2026/

No se pudo verificar en esta sesión: precios y dimensionamiento GPU 2026 de cualquier proveedor, tiempos de SLA, características de Claude Enterprise, voz y red-teaming de Copilot/Foundry, grafo de conocimiento de Glean, y la adquisición de Aleph Alpha por Cohere.
