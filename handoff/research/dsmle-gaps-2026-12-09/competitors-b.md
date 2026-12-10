# Competidores B: capacidades a finales de 2026 (solo documentacion oficial)

Fecha de lectura: 2026-12-09. Analista: DSMLE-COMP-B. Alcance: W&B, Comet (+Opik), ClearML, DataRobot, H2O.ai, Dataiku, ZenML, Kubeflow, y estado de Neptune.

Convenciones: "NO VERIFICADO" = no se pudo confirmar en la pagina oficial leida (la pagina era solo indice/navegacion, dio 404, o no se leyo). Cuando una celda dice solo "(nav)" significa que la documentacion lista el apartado pero la pagina leida no da detalle. Las URL son las paginas efectivamente consultadas.

## 0. Hallazgos de contexto (importantes)

- **Neptune.ai ya no existe como producto.** OpenAI anuncio la adquisicion (dic 2025). El servicio hospedado se apago el 2026-03-05 10:00 PST, sin altas ni pruebas nuevas, datos hospedados borrados; repos Helm/imagenes se borran el 2026-03-08; self-hosted con calendario individual via account manager. Guias de migracion oficiales hacia Comet, GoodSeed, Lightning AI, Minfx.ai, MLflow, Pluto, W&B y ZenML. Fuente: https://docs.neptune.ai/transition_hub (leido 2026-12-09). Implicacion: hueco de mercado de "tracker puro" y flujo de migracion Neptune -> MLflow que mymlflow podria atender.
- **W&B pertenece a CoreWeave** (adquisicion completada 2025-05-05) y **docs.wandb.ai redirige (301) a docs.coreweave.com**; W&B es ahora un producto dentro de **CoreWeave Forge** (lanzado 2026-09-30, junto a OpenPipe y marimo). Fuentes: https://docs.coreweave.com/forge-home ; busqueda sobre https://www.coreweave.com/news (leido 2026-12-09). La web wandb.ai/site/pricing tambien redirige a https://www.coreweave.com/forge-pricing.
- **Kubeflow Katib esta deprecado**: su pagina oficial dice "The Katib project is deprecated" y recomienda migrar a OptimizationJob en Kubeflow Trainer. https://www.kubeflow.org/docs/components/katib/ (2026-12-09).
- Dataiku: documentacion actual es **DSS 15**. Driverless AI: **1.11.1.1**. Kubeflow: docs v26.03 (distribucion 26.03).

---

## 1. Weights & Biases (CoreWeave Forge)

Docs: https://docs.coreweave.com/forge-home , https://docs.coreweave.com/products/wandb.md , https://docs.coreweave.com/platform/hosting.md , https://www.coreweave.com/forge-pricing (todas leidas 2026-12-09; docs.wandb.ai redirige alli). Mirrors de docs: https://docs.wandb.ai/models/sweeps

| Categoria | Capacidad (oficial) |
|---|---|
| Experiment tracking | Tracking, visualizacion y comparacion de experimentos, tablas, dashboards colaborativos. App movil iOS (GTC mar-2026, segun busqueda). |
| Notebooks / SDK / CLI | SDK Python + CLI (`wandb sweep`, `wandb agent`). marimo (notebooks) entra en Forge. Notebooks gestionados propios: NO VERIFICADO. |
| AutoML | No ofrece AutoML clasico. Agente ARIA (research agent, preview publico 2026-06-29) dentro de proyectos W&B; es asistencia, no AutoML. |
| Deep learning / GPU / distribuido | Entrenamiento y post-entrenamiento serverless (RL, SFT, distilacion) como productos CoreWeave Forge, no W&B. |
| Feature store | NO VERIFICADO (no se ofrece en docs leidas). |
| Versionado datos / lineage / validacion / etiquetado | Artifacts con versionado y lineage; Registry versionado de modelos y datasets con lineage. Validacion y etiquetado: NO VERIFICADO. |
| Model registry | Registry (modelos y datasets, versionado, lineage, handoff a despliegue). Automations para CI/CD (listadas en Forge). |
| Deployment / serving | Serverless Inference (CoreWeave, producto aparte, $5/mes en Pro segun pricing). No hay serving propio para modelos arbitrarios: NO VERIFICADO. |
| Monitoring | Weave: coste de produccion, trazas. Monitoreo de drift tabular: NO VERIFICADO. |
| Explainability / responsible AI | NO VERIFICADO. Weave redaccion de PII solo Enterprise. |
| Pipelines / orquestacion / CI-CD | Launch (jobs, colas, agentes sobre tu computo: Docker, Kubernetes, SageMaker, Vertex). Pagina de Launch existe sin aviso de deprecacion en el contenido leido, pero Forge Home no lista Launch (estado NO VERIFICADO). Automations. |
| LLMOps / GenAI | Weave: tracing, evaluaciones, prompt management, coste. Agent evaluations. |
| Hyperparameter tuning | Sweeps: grid, random, bayes; Hyperband (early_terminate); agentes paralelos; Optuna y Ax como motores alternativos. https://docs.wandb.ai/models/sweeps |
| Reproducibilidad | Artifacts versionados, config, lineage de runs. |
| Colaboracion / gobernanza | Reports, equipos, service accounts (Pro); roles personalizados, SSO, SCIM, audit logs, IP allowlist, HIPAA (Enterprise). SOC 2 Type II en todos. |
| Integraciones | Amplio ecosistema de frameworks (detalle no leido: NO VERIFICADO en esta pasada). |
| Gestion de costes | Weave: seguimiento de coste LLM; artifact TTL (Pro+). Dashboard de costes de infra: NO VERIFICADO. |
| Despliegue / precio | Multi-tenant "Forge" (GCP), Dedicated Cloud (AWS/GCP/Azure), Self-Managed (AWS/GCP/Azure/bare metal on-prem). Air-gapped: NO VERIFICADO (no mencionado). Precio: Free $0 (5 seats, 5 GB); Pro desde $60/mes (10 seats, 100 GB; empresas <50 empleados); Enterprise a medida. Licencia academica gratis. |

---

## 2. Comet (+ Opik)

Docs: https://www.comet.com/docs/v2/ , https://www.comet.com/docs/opik/ , https://www.comet.com/site/pricing/ (leidas 2026-12-09).

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Parametros, metricas, visualizaciones custom, comparacion; Jupyter y muchos frameworks. |
| Notebooks / SDK / CLI | SDK Python; integracion con notebooks. CLI: NO VERIFICADO. |
| AutoML | No. |
| Deep learning / GPU / distribuido | Tracking de runs distribuidos: NO VERIFICADO. |
| Feature store | NO VERIFICADO. |
| Datos / lineage / validacion | Artifacts: versionado de datasets (local o remoto) para reproducibilidad. Etiquetado: NO VERIFICADO. |
| Model registry | Registry: versiones, registrar modelos de experimentos, desplegar, webhooks para CI/CD. |
| Deployment / serving | Despliegue desde registry via webhooks/integracion (SageMaker app). Serving propio: NO VERIFICADO. |
| Monitoring | Model Production Monitoring (drift, rendimiento de clasificacion, ground truth, metricas custom); solo Enterprise segun pricing. |
| Explainability / responsible AI | NO VERIFICADO. |
| Pipelines / CI-CD | Webhooks del registry; orquestacion propia: NO VERIFICADO. |
| LLMOps / GenAI | **Opik** (open source, mismo codigo en cloud): tracing de LLM/tools/agentes con coste de tokens, evaluacion (alucinacion, recall de contexto, relevancia), LLM-as-judge, test suites desde trazas, prompt management + playground, evaluacion online con reglas, Optimizer con 6 algoritmos, 50+ integraciones, servidor MCP. Guardrails: no mencionado en la pagina leida. |
| Hyperparameter tuning | Comet Optimizer (config, analisis, paralelo, optimizadores de terceros). Algoritmos exactos: NO VERIFICADO (pagina 404). |
| Reproducibilidad | Artifacts + tracking de codigo/entorno (detalle NO VERIFICADO). |
| Colaboracion / gobernanza | SSO, cuentas de servicio, soporte con SLA, SOC 2, ISO 27001, HIPAA, GDPR (Enterprise). |
| Integraciones | OpenAI, Anthropic, LangChain y 50+ (Opik); amplio en MLOps. |
| Costes | Opik registra coste por token. Gestion de costes de infra: NO VERIFICADO. |
| Despliegue / precio | Cloud, VPC, on-prem; self-hosted (autoservicio, gestionado por Comet, on-prem). Region de datos US en Free/Pro. Comet MLOps: Free (1 usuario, 100 GB), Pro $19/usuario/mes (hasta 10), Enterprise a medida. Opik: OSS $0; Cloud Free (25k spans/mes); Pro $19/mes; Enterprise a medida. Air-gapped: NO VERIFICADO. |

---

## 3. ClearML

Docs: https://clear.ml/docs/latest/docs/ , https://clear.ml/pricing , https://clear.ml/docs/latest/docs/deploying_clearml/enterprise_deploy/air_gapped_env/ , https://clear.ml/docs/latest/docs/clearml_agent/clearml_agent_fractional_gpus/ (2026-12-09). Aviso: una fuente de comparacion marcaba antiguedad; precios leidos de la pagina de pricing actual.

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Metricas, artefactos, logs, versiones, comparacion. |
| Notebooks / SDK / CLI | SDK Python, clearml-agent, clearml-task CLI. Detalle de sesiones interactivas: NO VERIFICADO. |
| AutoML | No AutoML propio (HPO y pipelines si). |
| Deep learning / GPU / distribuido | Orquestacion GPU, colas, escalado; GPU fraccionales (basico en OSS/Free/Pro, dinamico y CFGI para Kubernetes solo Enterprise); GPUaaS; entrenamiento distribuido. |
| Feature store | NO VERIFICADO. |
| Datos / lineage / validacion | ClearML-Data: versionado de datasets sobre object storage/NAS; Hyper-Datasets (queries, rebalanceo, herramientas de anotacion) solo Scale/Enterprise. |
| Model registry | Repositorio de modelos en todos los niveles. |
| Deployment / serving | clearml-serving (beta) integrado con el repositorio de modelos; monitoreo de endpoints solo Scale/Enterprise (OSS solo metricas). GenAI App Engine: despliega LLMs en clusters GPU, RAG, RBAC y red autenticada (Enterprise). |
| Monitoring | Monitoreo de endpoints (Scale/Enterprise); dashboards de utilizacion GPU. Drift: NO VERIFICADO. |
| Explainability / responsible AI | NO VERIFICADO. |
| Pipelines / CI-CD | Pipelines en todos los niveles (pasos cacheados y registrados); triggers desde Pro. |
| LLMOps / GenAI | GenAI App Engine, fine-tuning e integracion de vector DB (Scale+). |
| Hyperparameter tuning | HPO con UI (Pro+). Algoritmos exactos: NO VERIFICADO. |
| Reproducibilidad | Captura de codigo/entorno/config por tarea, reejecucion via agentes (detalle NO VERIFICADO). |
| Colaboracion / gobernanza | SSO (Scale+), RBAC y LDAP (solo Enterprise), Platform Management Center (uso, actividad, costes por tenant). |
| Integraciones | Frameworks DL, Kubernetes, nubes. Detalle NO VERIFICADO. |
| Costes | Dashboard de uso/costes por tenant en Platform Management Center; cuotas GPU. |
| Despliegue / precio | Community gratis (hasta 3 usuarios, hospedado), Pro $15/usuario/mes + uso, Scale (VPC, a medida), Enterprise (VPC u on-prem, air-gapped), Open Source self-hosted 100% en GitHub. |

---

## 4. DataRobot (AutoML-first)

Docs: https://docs.datarobot.com/en/docs/index.html (indice), https://www.datarobot.com/pricing/ , busqueda sobre modos Autopilot (docs 11.0/11.1) (2026-12-09). Muchas paginas profundas son solo navegacion; se marca lo no confirmado.

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Workbench experiments con Leaderboard, comparacion de modelos, insights. |
| Notebooks / code-first / SDK | DataRobot Notebooks (con scheduling) y Codespaces conectables a IDE local/Git; clientes Python/R; API publica. |
| AutoML | Nucleo del producto. Modos Quick (por defecto), Autopilot (completo, progresion por tamanos de muestra 16%/32%/64%), Comprehensive (todos los blueprints; no para series temporales), Manual. Leaderboard, blueprints, recomendacion de modelo, Composable ML, series temporales (forecast vs actual, intervalos de prediccion), Visual AI. |
| Deep learning / GPU / distribuido | Blueprints de DL y workers GPU (se pueden entrenar blueprints adicionales en GPU). |
| Feature store | Feature Discovery y listas de features; pagina dedicada de feature store: NO VERIFICADO. |
| Datos / lineage / validacion / etiquetado | Data connections, EDA, Wrangler (recipe builder), editor SQL, transformaciones, data assets en Registry. Etiquetado: NO VERIFICADO. |
| Model registry | Registered models, Custom Model Workshop, execution environments, jobs. |
| Deployment / serving | Deployments, entornos de prediccion (Serverless y externos), APIs batch y tiempo real, Scoring Code; integraciones AzureML, SageMaker, Snowflake, SAP AI Core. |
| Monitoring | Service health, data drift, accuracy, fairness, metricas custom, uso, recursos, OpenTelemetry, moderation events; challenger models, retraining, humility rules. |
| Explainability / responsible AI | Feature Impact, Feature Effects, SHAP y XEMP, coeficientes, residuales; fairness; documentos de cumplimiento autogenerados con plantillas custom; auditoria de codigo de modelos. |
| Pipelines / orquestacion / CI-CD | Notebooks programados, jobs, flujos de aprobacion. Orquestador de pipelines tipo DAG: NO VERIFICADO. |
| LLMOps / GenAI | Agentes (build/evaluar/desplegar/monitorizar), LLM blueprints, playgrounds, vector DBs, prompt management, soporte MCP, NVIDIA NIM, moderacion/guardrails. |
| Hyperparameter tuning | Tuning automatico en Leaderboard (detalle de algoritmo NO VERIFICADO). |
| Reproducibilidad | Blueprints y proyectos versionados; detalle NO VERIFICADO. |
| Colaboracion / gobernanza | Activity logs, aprobaciones, Use Cases, value tracking, gestion de riesgo, control de acceso; apps no-code y custom. |
| Integraciones | Snowflake, SAP, Azure, AWS, NIM. |
| Costes | NO VERIFICADO (value tracking existe, no gestion de coste de infra). |
| Despliegue / precio | "On-prem, hibrido, cross-cloud" en web; docs: SaaS serverless y Self-Managed AI Platform (docs v11.1 separadas). VPC y air-gapped: NO VERIFICADO. Precio no publico (demo/contacto). |

---

## 5. H2O.ai (Driverless AI / H2O AI Cloud)

Docs: https://docs.h2o.ai/ , https://docs.h2o.ai/driverless-ai/1-11-lts/docs/userguide/index.html , https://docs.h2o.ai/mlops/ , https://docs.h2o.ai/featurestore/ (2026-12-09).

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Experimentos de DAI con logs y monitoreo; tracker generico: NO VERIFICADO. |
| Notebooks / SDK / CLI | Clientes Python y R; Notebook Engine (Jupyter gestionado) en AI Cloud; Wave apps. |
| AutoML | Driverless AI 1.11.1.1: ingenieria de features automatica, validacion, tuning, seleccion y despliegue; time series, NLP, imagen, no supervisado (experimental); recetas custom; wizard de configuracion. H2O-3 (open source) AutoML. Hydrogen Torch: DL no-code para imagen/video/audio/texto. Modelos fundacionales TabH2O (tabular) y TimeH2O. |
| Deep learning / GPU / distribuido | GPU y multi-GPU; multinodo en alfa. |
| Feature store | H2O Feature Store (workspaces, feature sets, ingesta, descubrimiento, jobs, API Python). Online/offline, lineage, time travel: NO VERIFICADO. |
| Datos / lineage / validacion / etiquetado | Conectores, visualizacion automatica; Label Genie (etiquetado asistido texto/imagen/audio); Document AI. |
| Model registry | H2O MLOps: registro de modelos (incl. soporte MLflow). |
| Deployment / serving | MLOps: deployments, batch scoring, Shapley/quick scoring/prediction intervals, Helm; pipelines MOJO/Python; Triton, runtimes Java/C++; eScorer para baja latencia. A/B, canary, shadow: NO VERIFICADO. |
| Monitoring | Seccion "Model monitoring" existe; drift: NO VERIFICADO en la pagina leida. |
| Explainability / responsible AI | MLI (regular y series temporales), AutoDoc (documentacion automatica), recetas MLI custom. Tecnicas concretas (Shapley, surrogate, DIA): NO VERIFICADO en la pagina leida. |
| Pipelines / CI-CD | Workflows (pipelines multi-paso programados). |
| LLMOps / GenAI | h2oGPTe, AI Super Agent, Eval Studio (benchmarks LLM/RAG), Cascade (fine-tuning/distilacion), Danube (SLM), Mississippi (VLM), Lightning. |
| Hyperparameter tuning | Automatico dentro de DAI; detalle NO VERIFICADO. |
| Reproducibilidad | AutoDoc, pipelines exportables; detalle NO VERIFICADO. |
| Colaboracion / gobernanza | Admin Center, Audit Trail, Telemetry (unidades/tokens IA), AI App Store. |
| Integraciones | Snowflake, conectores de datos, Triton, MLflow. |
| Costes | Telemetry rastrea consumo de AI units/tokens. |
| Despliegue / precio | AI Cloud: Hybrid, Managed, Cloud for Government; licencias standalone. H2O-3 open source. Precio no publico. Air-gapped: NO VERIFICADO. |

---

## 6. Dataiku (DSS 15)

Docs: https://doc.dataiku.com/dss/latest/ , https://doc.dataiku.com/dss/latest/machine-learning/index.html , busqueda sobre explicaciones (https://doc.dataiku.com/dss/latest/machine-learning/supervised/explanations.html) (2026-12-09). https://www.dataiku.com/pricing/ dio 404.

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Experiment tracking, model evaluations, comparaciones, soporte de modelos MLflow y modelos externos. |
| Notebooks / code-first | Recetas Python/R/SQL/Spark/PySpark/Scala, notebooks, Code Studios, webapps (Shiny, Dash, Streamlit, Bokeh), API Python. |
| AutoML | Visual ML: clasificacion/regresion, clustering, forecasting, causal, multi-target, deep learning, GLM, recomendacion, vision por computador, RL; AutoML, optimizacion avanzada, ensembling, reutilizacion de settings, ML diagnostics, stress test de modelos, particionado. |
| Deep learning / GPU / distribuido | Visual DL; ejecucion contenerizada en Kubernetes (EKS/AKS/GKE/OpenShift). GPU: NO VERIFICADO en paginas leidas. |
| Feature store | Feature Store incluido. |
| Datos / lineage / validacion / etiquetado | Data catalog, data lineage, checks y reglas de calidad de datos, metricas; labeling y ML-assisted labeling; similarity search. |
| Model registry | Saved models versionados + Deployer; (Govern node para gobernanza). |
| Deployment / serving | API Node + API Deployer (tiempo real), Deployer para bundles de produccion, escenarios de automatizacion. |
| Monitoring | Drift analysis, evaluaciones, monitorizacion unificada. |
| Explainability / responsible AI | Importancia por Shapley, partial dependence, explicaciones individuales (Shapley/ICE, tambien via API Node y Score recipe); AI Governance. Fairness y generador de documentos de modelo: NO VERIFICADO. |
| Pipelines / CI-CD | Flow visual, escenarios, deployer de proyectos, automatizacion. |
| LLMOps / GenAI | LLM Mesh (conexiones, guardrails, control de coste, rate limiting, evaluacion), Prompt Studios, recipe de prompt, fine-tuning, agentes visuales y de codigo, MCP server, A2A, Slack/Teams, tracing y evaluacion de agentes. |
| Hyperparameter tuning | Optimizacion avanzada de modelos en Visual ML (detalle NO VERIFICADO). |
| Reproducibilidad | Flow versionado con Git, bundles. |
| Colaboracion / gobernanza | AI Governance (Govern node), seguridad, catalogo, proyectos colaborativos. |
| Integraciones | Spark, Snowflake, K8s, MLflow, Slack/Teams (conectores adicionales: NO VERIFICADO). |
| Costes | LLM Mesh: control de coste y rate limiting. |
| Despliegue / precio | Self-managed (AWS/Azure/GCP, K8s, Docker, on-prem), Dataiku Cloud Stacks. Precio: no publico (pagina 404). Air-gapped: NO VERIFICADO. |

---

## 7. ZenML (referencia open source)

Docs: https://docs.zenml.io/ , https://docs.zenml.io/getting-started/core-concepts , https://www.zenml.io/pricing (2026-12-09).

| Categoria | Capacidad |
|---|---|
| Experiment tracking | Via integraciones (MLflow, W&B, Comet, etc.): NO VERIFICADO en las paginas leidas; los modelos/artefactos se versionan en el servidor. |
| Notebooks / SDK / CLI | SDK Python y CLI; stacks abstraen infra. |
| AutoML | No. |
| Deep learning / GPU / distribuido | Via step operators/orquestadores: NO VERIFICADO. |
| Feature store | NO VERIFICADO. |
| Datos / lineage / validacion | Artefactos versionados con cache; lineage no descrito explicitamente en las paginas leidas. |
| Model registry | Modelos y versiones como entidades de primera clase ("Model" con versiones enlazadas a artefactos); "model control plane" no nombrado en paginas leidas. |
| Deployment / serving | Deployers: pipelines como servidores HTTP de larga ejecucion (Docker deployer local). |
| Monitoring | Pro: ingenieros IA que vigilan agentes/pipelines, alertas, evals programadas. Drift: NO VERIFICADO. |
| Explainability | NO VERIFICADO. |
| Pipelines / CI-CD | Nucleo: pipelines portables ML/LLM/agentes sobre orquestadores; webhooks y triggers por eventos (Pro). |
| LLMOps / GenAI | Pipelines LLM/agentes, guia LLMOps; Kitaru (traces, evals, replay) Apache 2.0. |
| HPO | NO VERIFICADO. |
| Reproducibilidad | Cache, stacks, versionado de artefactos. |
| Colaboracion / gobernanza | Secrets store centralizado (AWS/GCP/Azure/Vault); Enterprise: SSO SAML/OIDC, SCIM, roles custom, audit logs. |
| Integraciones | Orquestadores y nubes via stack components. |
| Costes | NO VERIFICADO. |
| Despliegue / precio | OSS Apache 2.0 gratis self-hosted; Pro Starter $39/mes SaaS (100 pipeline runs/mes); Pro Enterprise a medida (tu nube u on-prem incl. air-gapped). |

---

## 8. Kubeflow (referencia open source)

Docs: https://www.kubeflow.org/docs/ , /docs/components/trainer/overview/ , /docs/components/katib/ , /docs/components/hub/ (2026-12-09). Release de distribucion 26.03.

| Categoria | Capacidad |
|---|---|
| Experiment tracking | No hay tracker propio en las paginas leidas (Pipelines guarda metadatos de runs); NO VERIFICADO. |
| Notebooks / SDK / CLI | Kubeflow Notebooks; Kubeflow SDK Python; Workspaces; Kale; MCP Server; Dashboard. |
| AutoML | No AutoML clasico; Katib (HPO/NAS) deprecado. |
| Deep learning / GPU / distribuido | **Trainer**: PyTorch, MLX, HuggingFace, DeepSpeed, Megatron-LM, JAX, XGBoost; multi-nodo multi-GPU, MPI, blueprints de fine-tuning LLM, Kueue/Volcano/YuniKorn/KAI/Slurm Bridge, cache de datos distribuido. Spark Operator. |
| Feature store | Feast listado en ecosistema (no subproyecto central). |
| Datos / lineage / validacion | NO VERIFICADO (metadatos en Pipelines/Hub). |
| Model registry | **Kubeflow Hub** (antes Model Registry): registro, Model Catalog, UI, API REST, cliente Python. |
| Deployment / serving | KServe (ecosistema). |
| Monitoring | NO VERIFICADO. |
| Explainability | NO VERIFICADO. |
| Pipelines / CI-CD | Kubeflow Pipelines (v2; v1 legacy). |
| LLMOps / GenAI | Fine-tuning LLM en Trainer; MCP Server; OGX en ecosistema. |
| Hyperparameter tuning | Katib (deprecado) -> OptimizationJob en Trainer. |
| Reproducibilidad | Pipelines y TrainJob/Runtime declarativos en Kubernetes. |
| Colaboracion / gobernanza | Multi-usuario via Dashboard/Kubernetes (RBAC k8s). Detalle NO VERIFICADO. |
| Integraciones | Ecosistema Kubernetes (Kueue, JobSet, Spark, Feast, Elyra). |
| Costes | NO VERIFICADO. |
| Despliegue / precio | Open source, requiere Kubernetes; cloud u on-prem; sin precio (distribuciones de terceros fuera de alcance). |

---

## 9. Lo que todos tienen (table stakes, ya cubiertos por MLflow o esperables)

1. **Tracking de experimentos** con comparacion visual de runs (todos salvo Kubeflow puro).
2. **Versionado de artefactos y modelos con registry** (W&B Registry, Comet Registry, ClearML repo de modelos, DataRobot/H2O/Dataiku, Kubeflow Hub).
3. **SDK Python** y API; la mayoria con CLI.
4. **Integraciones con frameworks y nubes principales**.
5. **Opcion self-hosted/on-prem ademas de SaaS** (todos menos DataRobot/Dataiku/H2O claramente publicados en detalle; Dataiku y H2O si self-managed).
6. **Capa LLMOps/GenAI**: W&B Weave, Opik, ClearML GenAI App Engine, DataRobot agentes, H2O h2oGPTe/Eval Studio, Dataiku LLM Mesh, ZenML LLM pipelines. En 2026 es ya requisito de mercado: tracing, evals, prompt management.
7. **Controles de acceso/SSO** en niveles de pago.

## 10. Diferenciadores (y brechas para mymlflow)

Los tres AutoML-first (DataRobot, H2O, Dataiku) son los comparables directos de un producto basado en PyCaret/AutoML. Lo que ofrecen y mymlflow/PyCaret normalmente no:

| Diferenciador | Quien | Nota para mymlflow |
|---|---|---|
| AutoML con **modos de profundidad** (Quick/Autopilot/Comprehensive/Manual) y Leaderboard con blueprints | DataRobot | PyCaret compare_models es equivalente basico; faltan modos y recomendacion de modelo. |
| **Feature engineering automatico** + modelos DL tabulares/imagen/texto, series temporales, recetas custom, AutoDoc | H2O Driverless AI | Documentacion automatica de modelos (AutoDoc / compliance docs) es muy valorado en empresas reguladas. |
| **Documentos de cumplimiento autogenerados** y auditoria de codigo | DataRobot, H2O AutoDoc | Candidato de bajo coste: informe PDF/MD por modelo. |
| **Explicabilidad integrada**: SHAP, PDP, ICE, explicaciones individuales, fairness | DataRobot, H2O MLI, Dataiku | PyCaret ya expone SHAP/interpret_model; falta fairness/sesgo por subpoblacion. |
| **Monitoreo de produccion** (drift, accuracy, fairness, challengers, humility rules) | DataRobot (completo), Comet (Enterprise), ClearML (Enterprise) | Brecha tipica del ecosistema MLflow. |
| **Feature store** | H2O, Dataiku, (Feast con Kubeflow) | NO ofrecido por W&B/Comet/ClearML en lo leido. |
| **Visual Flow + gobernanza de IA** (Govern node, aprobaciones, catalogo, lineage) | Dataiku, DataRobot | Diferenciador de plataforma empresarial; flujo de aprobaciones de promocion de modelos es asequible. |
| **Etiquetado asistido** | H2O Label Genie, Dataiku ML-assisted labeling, ClearML Hyper-Datasets | NO VERIFICADO en DataRobot. |
| **Orquestacion GPU/GPU fraccional/GPUaaS** | ClearML | Fuera de alcance de AutoML tabular. |
| **Entrenamiento distribuido y fine-tuning LLM nativo K8s** | Kubeflow Trainer, W&B/CoreWeave | Fuera de alcance. |
| **Sweeps maduros** (bayes + Hyperband + Optuna/Ax) | W&B | PyCaret tune_model usa Optuna/scikit-optimize; paridad parcial. |
| **Observabilidad LLM open source con precio abierto** | Opik (OSS gratis, Pro $19/mes) | Referencia de precio para un tier LLM. |
| **Modelos de cuenta/trial**: Free + Pro + Enterprise con limites claros (ClearML Community 3 usuarios/100 GB; W&B Free 5 seats/5 GB; Comet Free 1 usuario/100 GB) | varios | Util para fijar los limites de cuentas de evaluacion. |
| **Hosting en nube de proveedor**: W&B ya forma parte de CoreWeave (docs/pricing migrados) | W&B | Riesgo de cambio de producto/URLs; Neptune cerrado: oportunidad de migracion. |
| **Sin precio publico, venta por licencia/demo** | DataRobot, H2O, Dataiku | Alineado con el modelo de venta de licencia de mymlflow. |

## 11. Limitaciones de esta investigacion

- Muchas paginas profundas de DataRobot, H2O, Dataiku y Kubeflow eran indices de navegacion; celdas marcadas NO VERIFICADO no implican ausencia de la funcion.
- Paginas 404 en esta pasada: Comet Optimizer, W&B sweeps en coreweave (se uso busqueda de mirror), Dataiku pricing, H2O Eval Studio (se uso pagina principal docs.h2o.ai).
- Precios: solo W&B/CoreWeave, Comet, Opik, ClearML y ZenML publican cifras; DataRobot/H2O/Dataiku no (contacto/demo).
- Sin confirmar: estado final de W&B Launch tras la migracion a CoreWeave; disponibilidad air-gapped en W&B, Comet, DataRobot, H2O y Dataiku.
