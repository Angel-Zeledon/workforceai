# Competidores A: MLflow OSS, Azure ML, SageMaker AI, Vertex AI, Databricks Mosaic AI

Fecha de lectura: 2026-12-09. Solo fuentes oficiales (mlflow.org, learn.microsoft.com, docs.aws.amazon.com, docs.cloud.google.com, docs.databricks.com).
Metodo: ~40 lecturas de paginas oficiales via WebFetch. El resumen de cada pagina lo produce un modelo pequeno, asi que las cifras exactas (versiones, fechas) conviene reconfirmarlas antes de citarlas externamente.
Convencion: "NO VERIFICADO" = no se pudo confirmar en una pagina oficial leida en esta pasada. Es una limitacion de la lectura, no una afirmacion de que la capacidad no exista.

Notas de contexto detectadas:
- Vertex AI aparece en la documentacion de Google rebautizado como "Gemini Enterprise Agent Platform" (Workbench, Pipelines y Experiments con prefijo "Agent Platform"). Las URLs siguen en /vertex-ai/.
- Prompt flow (Azure ML y Foundry) se retira el 2027-04-20 (aviso oficial). Migracion a Microsoft Agent Framework.
- Vertex Explainable AI figura como deprecado desde 2026-03-16 y con acceso hasta 2027-03-16 o despues.
- SageMaker Model Monitor "ya no esta abierto a nuevos clientes", sin nuevas funciones planificadas (AWS lo anuncia en la propia pagina).
- Databricks: "Lakehouse Monitoring" ahora es "Data profiling" dentro de "Data quality monitoring". AutoML ya no viene incluido como libreria en Databricks Runtime 18.0 ML.

---

## 1. MLflow OSS (3.x)

Releases 2026 leidas en https://mlflow.org/releases: 3.10 (23 feb) a 3.18 (2 nov). Cadencia aproximada mensual.

| Categoria | Capacidad (1-2 lineas) | URL |
|---|---|---|
| Experiment tracking | Parametros, metricas, artefactos, autologging, comparacion y tablas de runs; vistas compartibles de la tabla de runs (3.15). | https://mlflow.org/docs/latest/ml/ |
| Notebooks / SDK / CLI | Python SDK, REST API, CLI (`mlflow agent setup` en 3.14). No incluye IDE/notebooks propios. NO VERIFICADO el resto. | https://mlflow.org/releases |
| AutoML | NO VERIFICADO (no es parte de MLflow; se delega a librerias). | n/a |
| Deep learning / GPU / distribuido | Integraciones de libreria (PyTorch, TF, Keras, Spark MLlib). No orquesta computo. | https://mlflow.org/docs/latest/ml/ |
| Feature store | NO VERIFICADO (no hay feature store en MLflow). | n/a |
| Datos: versionado/lineage/validacion/etiquetado | Datasets de evaluacion versionados y datasets de entrada logueados. Revisión humana: "Review Queues" (3.14). Sin validacion de datos propia. | https://mlflow.org/releases |
| Model registry | Versionado, alias, tags, lineage, flujo de revision. LoggedModel presente en la API (la integracion de AWS lista llamadas Create/Search/FinalizeLoggedModel). | https://mlflow.org/docs/latest/ml/ ; https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow.html |
| Deployment / serving | Servidor REST con validacion de entrada, inferencia batch, despliegue a local/contenedor/nube. Sin autoscaling, canary ni shadow propios. Deployment jobs: NO VERIFICADO en docs oficiales de OSS (si aparece en Databricks). | https://mlflow.org/docs/latest/ml/ |
| Monitoring | "Production monitoring" de apps GenAI (scorers sobre trazas). Drift de ML clasico: NO VERIFICADO. | https://mlflow.org/docs/latest/genai/ |
| Explainabilidad / RAI | NO VERIFICADO (SHAP via `mlflow.evaluate`/flavors previo, no confirmado en esta pasada). | n/a |
| Pipelines / CI-CD | NO VERIFICADO. Pytest para regresion GenAI (3.14). | https://mlflow.org/releases |
| LLMOps / GenAI | Tracing compatible con OpenTelemetry y GenAI semantic conventions, 100+ integraciones; evaluacion LLM-as-judge (judges prehechos y custom), evaluacion multi-turn y simulacion de conversaciones (3.10); Prompt Registry con versiones inmutables, alias, diff y model config; optimizacion automatica de prompts; AI Gateway (limites, presupuesto, guardrails 3.12, gobernanza de coding agents 3.13); deteccion automatica de problemas en agentes (3.11/3.18); MCP Registry (3.15); Agent Skill Registry experimental (3.18); LLM Playground (3.14); coste de trazas (3.10); archivado de trazas a object storage (3.13). | https://mlflow.org/docs/latest/genai/ ; https://mlflow.org/docs/latest/genai/prompt-registry/ ; https://mlflow.org/releases |
| Hyperparameter tuning | NO VERIFICADO en esta pasada (la pagina ML no lo describe). | https://mlflow.org/docs/latest/ml/ |
| Reproducibilidad / entornos | UV dependency locking (3.11), serializacion sin pickle (3.11). | https://mlflow.org/releases |
| Colaboracion / governance | RBAC con Admin UI (3.13), permisos finos con DENY (3.17), workspaces multi-tenant opt-in (3.10, requiere BD SQL), SSO y plugins de auth. Auditoria: NO VERIFICADO. | https://mlflow.org/docs/latest/self-hosting/ ; https://mlflow.org/releases |
| Integraciones | Dev: Databricks, SageMaker, Azure ML, GCP, Nebius como ofertas gestionadas. Tracing de Claude Code, Codex, Gemini CLI, Qwen Code, OpenCode, Hermes (3.11-3.14). | https://mlflow.org/docs/latest/self-hosting/ |
| Costes | Coste de tokens/trazas y limites/alertas de presupuesto en gateway (3.10, 3.11). | https://mlflow.org/releases |
| Despliegue de la plataforma | Self-host: Docker Compose, Helm chart oficial (3.13), SQLite por defecto desde 3.7 y PostgreSQL recomendado, S3/GCS/Azure Blob. Air-gapped: la pagina no lo trata (NO VERIFICADO). Es el unico del grupo que es 100% self-host libre. | https://mlflow.org/docs/latest/self-hosting/ |

---

## 2. Azure Machine Learning

Docs actualizadas 2026-10-19 segun cabecera de Microsoft Learn.

| Categoria | Capacidad | URL |
|---|---|---|
| Experiment tracking | Workspace compatible con MLflow (no aloja servidor MLflow, usa las APIs). SDK v2 ya no incluye logging propio: se usa MLflow. Soporte limitado en R y Java. MLflow Projects (`MLproject`) se retira en septiembre 2026. | https://learn.microsoft.com/en-us/azure/machine-learning/concept-mlflow?view=azureml-api-2 |
| Notebooks / SDK / CLI | Studio con notebooks Jupyter gestionados, VS Code web/desktop, SDK Python v2, CLI v2, REST/ARM. | https://learn.microsoft.com/en-us/azure/machine-learning/overview-what-is-azure-machine-learning |
| AutoML | AutoML por UI y SDK. | misma pagina overview |
| Deep learning / GPU / distribuido | Entrenamiento multinodo con PyTorch, TF, MPI (Horovod) en clusters, Kubernetes o computo serverless; Spark via serverless Spark o Synapse. Entrenamiento masivamente paralelo. | overview |
| Feature store | Managed feature store (tipo de workspace compartible): feature sets versionados e inmutables, materializacion gestionada con Spark serverless, backfill, point-in-time joins, offline ADLS Gen2 y online Redis, RBAC, consumible desde Databricks. | https://learn.microsoft.com/en-us/azure/machine-learning/concept-what-is-managed-feature-store?view=azureml-api-2 |
| Datos: versionado/lineage/validacion/etiquetado | Data labeling (imagen y texto), lineage entre jobs y assets, snapshots de codigo, integracion con Microsoft Purview. Validacion de datos: solo señal de data quality en monitoring. | overview |
| Model registry | Registro de modelos MLflow y no-MLflow, gestionable por SDK/CLI/studio. Registries entre workspaces: NO VERIFICADO en esta pasada. | concept-mlflow |
| Deployment / serving | Endpoints online gestionados (traffic split, mirror traffic para despliegue seguro, autoscaling por uso, Triton/BYOC, Kubernetes), batch endpoints (autoscale por jobs, scale-to-zero, prioridad baja, tambien pipelines), "standard deployments" serverless de modelos fundacionales facturados por token. Online sin scale-to-zero segun tabla. | https://learn.microsoft.com/en-us/azure/machine-learning/concept-endpoints?view=azureml-api-2 |
| Monitoring | Señales: data drift, prediction drift, data quality, feature attribution drift (preview), model performance con ground truth (preview), seguridad/calidad GenAI (preview). Alertas via AML o Event Grid, ventanas lookback con offset (util para etiquetas tardias). Dependiente de Spark; no soporta AllowOnlyApprovedOutbound. | https://learn.microsoft.com/en-us/azure/machine-learning/concept-model-monitoring?view=azureml-api-2 |
| Explainabilidad / RAI | Responsible AI dashboard: fairness (Fairlearn), error analysis, interpretabilidad (InterpretML), counterfactuals (DiCE), causal (EconML), scorecard PDF. Limitado a tabular y sklearn MLflow, 5k puntos; no soporta modelos AutoML. | https://learn.microsoft.com/en-us/azure/machine-learning/concept-responsible-ai-dashboard?view=azureml-api-2 |
| Pipelines / CI-CD | Pipelines programables por calendario o HTTPS, Event Grid, GitHub Actions y Azure DevOps, provider de Airflow, designer sin codigo. | overview |
| LLMOps / GenAI | Model catalog (cientos de modelos), prompt flow (retiro 2027-04-20), eval y monitoreo GenAI en preview; el camino estrategico es Microsoft Foundry y Agent Framework. Tracing/prompt registry propios: NO VERIFICADO. | overview |
| Hyperparameter tuning | Sweep jobs sobre cualquier comando parametrizado, visualizacion en studio. | overview |
| Reproducibilidad / entornos | Entornos y assets versionados, snapshots de codigo, auditoria hasta commit y entorno. | overview |
| Collaboration / governance | RBAC de Azure, workspaces compartidos, VNets/NSG, Key Vault, ACR tras VNet, claves gestionadas por cliente, aislamiento de red gestionado, lineage. | overview ; concept-endpoints |
| Integraciones | Synapse, Databricks, Arc, Blob/SQL, App Service, Purview, Event Grid, Airflow. | overview |
| Costes | Facturacion por computo, por token (standard deployments), serverless; coste visible a nivel de feature store. Centro de costes dedicado: NO VERIFICADO. | concept-endpoints ; feature store |
| Despliegue de la plataforma | Servicio gestionado en Azure (los datos no salen de la region). Kubernetes con Azure Arc para correr en cualquier sitio. No self-host libre ni air-gapped (NO VERIFICADO para nubes soberanas). | overview |

---

## 3. Amazon SageMaker AI

Limitacion: la pagina oficial de "features" (whatis-features) conserva texto de re:Invent 2024; no refleja novedades 2025-2026. Para HyperPod, Canvas, JumpStart, Feature Store, Pipelines solo hay descripciones de esa pagina.

| Categoria | Capacidad | URL |
|---|---|---|
| Experiment tracking | MLflow gestionado: MLflow Apps (versiones 3.16 en regiones listadas) y Tracking Servers (hasta MLflow 3.0), tracing GenAI, registro automatico al SageMaker Model Registry, IAM RBAC, CloudTrail y EventBridge, limite de descarga 200 MB. SageMaker Experiments sigue existiendo. | https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow.html |
| Notebooks / SDK / CLI | Studio con JupyterLab, Code Editor (VS Code OSS), RStudio, Studio Classic; ejecucion programada de notebooks; SDK Python (ModelBuilder), boto3, CLI, CloudFormation. | https://docs.aws.amazon.com/sagemaker/latest/dg/whatis-features.html |
| AutoML | Autopilot (clasificacion/regresion), Canvas (no-code), AutoML step en Pipelines. | whatis-features |
| Deep learning / GPU / distribuido | HyperPod (clusters resilientes siempre activos para LLMs), recipes (NeMo/Neuronx), task governance en EKS, training plans (reserva de GPU), Training Compiler, Debugger. | whatis-features |
| Feature store | Online (baja latencia) y offline. Detalle 2026 NO VERIFICADO. | whatis-features |
| Datos: versionado/lineage/validacion/etiquetado | Ground Truth (etiquetado), Data Wrangler, ML Lineage Tracking, Augmented AI (revision humana), Lakehouse y Catalog (DataZone) en SageMaker unificado. | whatis-features ; https://docs.aws.amazon.com/sagemaker/latest/dg/whatis.html |
| Model registry | Versionado, lineage, flujo de aprobacion, despliegue entre cuentas; Model Cards; Model Dashboard. | whatis-features |
| Deployment / serving | Real-time, serverless, asincrono (hasta 1 GB y 1 h), batch transform, shadow tests, autoscaling, Inference Recommender, Neo. Blue/green, canary y componentes de inferencia: NO VERIFICADO en esta pasada. | https://docs.aws.amazon.com/sagemaker/latest/dg/deploy-model.html |
| Monitoring | Model Monitor: calidad de datos, calidad de modelo, bias drift, feature attribution drift, programacion y CloudWatch. Aviso oficial: cerrado a nuevos clientes, sin funciones nuevas. Monitoreo de calidad GenAI en endpoints real-time aparece como pagina aparte. Solo tabular; no multi-model endpoints. | https://docs.aws.amazon.com/sagemaker/latest/dg/model-monitor.html |
| Explainabilidad / RAI | Clarify (sesgo y explicabilidad), Model Cards, Debugger. | whatis-features |
| Pipelines / CI-CD | Model Building Pipelines, SageMaker Projects (CI/CD), EventBridge. | whatis-features |
| LLMOps / GenAI | JumpStart (modelos preentrenados, ajuste fino, despliegue 1 clic), MLflow tracing, Partner AI Apps, Amazon Bedrock dentro de la familia. Evaluacion y prompt registry propios: NO VERIFICADO. | whatis-features ; mlflow page |
| Hyperparameter tuning | Automatic Model Tuning: NO VERIFICADO en esta pasada. | n/a |
| Reproducibilidad / entornos | Lineage, Experiments, Projects. Detalle: NO VERIFICADO. | whatis-features |
| Collaboration / governance | Espacios compartidos en domain, Role Manager (IAM por persona), IAM Identity Center, CloudTrail, Model Cards. | whatis-features |
| Integraciones | EMR desde Studio, Glue/Athena/Redshift en SageMaker unificado, Partner AI Apps. | whatis.html |
| Costes | Training plans (coste predecible), serverless. Gestion de costes: NO VERIFICADO. | whatis-features |
| Despliegue de la plataforma | Solo gestionado en AWS (MLflow tracking server en cuenta de servicio de SageMaker, artefactos en tu S3). Sin self-host ni air-gapped. | mlflow page |

---

## 4. Google Vertex AI (docs: "Gemini Enterprise Agent Platform")

| Categoria | Capacidad | URL |
|---|---|---|
| Experiment tracking | Vertex Experiments (runs, params, metricas, series temporales) sobre ML Metadata, TensorBoard gestionado. MLflow: NO mencionado en la pagina leida. | https://docs.cloud.google.com/vertex-ai/docs/experiments/intro-vertex-ai-experiments |
| Notebooks / SDK / CLI | Workbench: JupyterLab, GPU, contenedores custom, executor programado, Git, BigQuery, VPC, CMEK, Workforce Identity. No admite extensiones JupyterLab de terceros. | https://docs.cloud.google.com/vertex-ai/docs/workbench/introduction |
| AutoML | AutoML imagen (clasificacion, deteccion) y tabular (clasificacion/regresion, forecasting) segun pagina de tipos. Texto y video: NO VERIFICADO. | https://docs.cloud.google.com/vertex-ai/docs/start/automl-model-types |
| Deep learning / GPU / distribuido | Entrenamiento gestionado serverless, multinodo distribuido, PyTorch/TF/sklearn/XGBoost. | https://docs.cloud.google.com/vertex-ai/docs/start/introduction-unified-platform |
| Feature store | Feature Store sobre BigQuery (BigQuery como offline), Bigtable online serving, registry de feature groups, feature monitors. "Optimized online serving" deprecado (sunset 2027-02-17). | https://docs.cloud.google.com/vertex-ai/docs/featurestore/latest/overview |
| Datos: versionado/lineage/validacion/etiquetado | ML Metadata y Knowledge Catalog para lineage; datasets gestionados. Etiquetado: NO VERIFICADO. | https://docs.cloud.google.com/vertex-ai/docs/pipelines/introduction |
| Model registry | Versiones, evaluacion, despliegue a endpoints y batch; admite modelos externos. | https://docs.cloud.google.com/vertex-ai/docs/start/introduction-mlops |
| Deployment / serving | Online (endpoint con recursos dedicados) y batch (BatchPredictionJob sin endpoint). Autoscaling, traffic split, scale-to-zero: la pagina leida no los trata (NO VERIFICADO). | https://docs.cloud.google.com/vertex-ai/docs/predictions/overview |
| Monitoring | Model Monitoring v2 (Preview): drift de entrada y salida (Jensen-Shannon, L-infinity), attribution drift con SHAP, jobs programados u on-demand, modelos registrados incluso servidos fuera de Vertex, tabular. v1 para endpoints en produccion (alertas por correo, skew). | https://docs.cloud.google.com/vertex-ai/docs/model-monitoring/overview |
| Explainabilidad / RAI | Explainable AI (Shapley muestreado, integrated gradients, XRAI, example-based): deprecado 2026-03-16, acceso hasta 2027-03-16 o posterior. | https://docs.cloud.google.com/vertex-ai/docs/explainable-ai/overview |
| Pipelines / CI-CD | Pipelines serverless con Kubeflow Pipelines SDK o TFX, DAG de contenedores, lineage con ML Metadata. | https://docs.cloud.google.com/vertex-ai/docs/pipelines/introduction |
| LLMOps / GenAI | Gen AI evaluation: rubricas adaptativas (recomendadas), rubricas estaticas, metricas de computo, funciones custom; datasets subidos, de logs de produccion o sinteticos; evaluacion de agentes con trazas. Agent Runtime/Engine: runtime serverless, Sessions, Memory Bank, Cloud Trace, Example Store, ADK/LangChain/LangGraph/A2A, VPC-SC, CMEK. Monitoreo online de evals: NO mencionado. | https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/evaluation-overview ; https://docs.cloud.google.com/vertex-ai/generative-ai/docs/agent-engine/overview |
| Hyperparameter tuning | Vizier (bayesiana por defecto, random, grid) como servicio independiente y base del tuning de entrenamiento custom. | https://docs.cloud.google.com/vertex-ai/docs/vizier/overview |
| Reproducibilidad / entornos | Contenedores prebuilt/custom, metadata de runs. | experiments |
| Collaboration / governance | IAM, VPC-SC, CMEK, Workforce Identity, Access Transparency/Approval, HIPAA (en Agent Runtime). | agent-engine page |
| Integraciones | BigQuery (feature store, notebooks), Bigtable, Spark gestionado, Knowledge Catalog. | varias |
| Costes | Monitoring v2 gratis en Preview pero se pagan servicios usados. Resto: NO VERIFICADO. | model-monitoring |
| Despliegue de la plataforma | Solo gestionado en Google Cloud. LocalEndpoint solo para pruebas. Sin self-host ni air-gapped (NO VERIFICADO para Google Distributed Cloud). | predictions overview |

---

## 5. Databricks Mosaic AI

| Categoria | Capacidad | URL |
|---|---|---|
| Experiment tracking | MLflow gestionado (tracking, comparacion, ciclo de vida). | https://docs.databricks.com/aws/en/machine-learning/ |
| Notebooks / SDK / CLI | NO VERIFICADO en esta pasada (notebooks nativos de Databricks conocidos, pagina no leida). | n/a |
| AutoML | Clasificacion, regresion y forecasting (Prophet, Auto-ARIMA, DeepAR en serverless) por UI o API; notebooks "glass-box" por trial; SHAP opcional. Desde DBR 18.0 ML no viene como libreria incluida. | https://docs.databricks.com/aws/en/machine-learning/automl/ |
| Deep learning / GPU / distribuido | AI Runtime con computo GPU serverless, ejemplos con Ray, TorchDistributor, DeepSpeed. | https://docs.databricks.com/aws/en/machine-learning/ |
| Feature store | Feature Engineering en Unity Catalog: tablas de features y Feature Views (recomendadas para proyectos nuevos), online feature store sobre Lakebase, feature serving, calculo on-demand, point-in-time joins, Stream Feature Views sub-segundo, lineage automatico modelo-features. | https://docs.databricks.com/aws/en/machine-learning/feature-store/ |
| Datos: versionado/lineage/validacion/etiquetado | Lineage de UC (tablas, modelos, funciones), `mlflow.log_input`; anomaly detection de frescura y completitud por esquema. Etiquetado: NO VERIFICADO. | https://docs.databricks.com/aws/en/data-quality-monitoring/ |
| Model registry | Modelos en Unity Catalog: alias (Champion), tags, lineage, permisos como securable, acceso entre workspaces del mismo metastore, Delta Sharing entre regiones/cuentas, MLflow 3 con LoggedModel y registro UC por defecto, deployment jobs con log de actividad. | https://docs.databricks.com/aws/en/machine-learning/manage-model-lifecycle/ |
| Deployment / serving | Model Serving serverless: modelos custom MLflow, Foundation Model APIs (pay-per-token), provisioned throughput, modelos externos (OpenAI, Anthropic), >25K QPS con <50 ms de overhead, feature lookup automatico, serving de agentes. GPU, traffic split, scale-to-zero, inference tables: NO confirmados en la pagina leida. | https://docs.databricks.com/aws/en/machine-learning/model-serving/ |
| Monitoring | Data profiling (antes Lakehouse Monitoring): estadisticas, drift contra baseline o ventanas, monitoreo de inference tables de endpoints y modelos, metricas custom, alertas; serverless facturado como DBUs. Ground truth/etiquetas tardias: no mencionado en la pagina leida. | https://docs.databricks.com/aws/en/data-quality-monitoring/ |
| Explainabilidad / RAI | SHAP en notebooks de AutoML. Resto: NO VERIFICADO. | automl |
| Pipelines / CI-CD | Deployment jobs ligados a modelos UC. Workflows/Asset Bundles: NO VERIFICADO. | manage-model-lifecycle |
| LLMOps / GenAI | Evaluacion MLflow GenAI con scorers (LLM judges prehechos como Correctness, Completeness, Fluency, scorers registrados reutilizables), `mlflow.genai.evaluate`, scoring automatico de una muestra de produccion, AI Gateway (permisos, limites de uso, payload logging). La pagina de Agent Evaluation actual esta unificada con MLflow GenAI (no se menciona Review App). Fine-tuning, RAG/Vector Search: NO VERIFICADO. | https://docs.databricks.com/aws/en/generative-ai/agent-evaluation/ |
| Hyperparameter tuning | Dentro de AutoML (entrenamiento y tuning distribuido). Hyperopt/Optuna: NO VERIFICADO. | automl |
| Reproducibilidad / entornos | Notebooks de cada trial reproducibles. Resto NO VERIFICADO. | automl |
| Collaboration / governance | Unity Catalog como capa unica: permisos, lineage, audit logs, Governance Hub con salud de datos. | manage-model-lifecycle ; data-quality-monitoring |
| Integraciones | Delta Sharing, modelos externos, Azure ML (puede registrar/trackear desde Databricks, per docs de Azure). | varias |
| Costes | Monitoring facturado por DBUs serverless (`DATA_QUALITY_MONITORING`); serving pay-per-token o provisioned. | data-quality-monitoring ; model-serving |
| Despliegue de la plataforma | Gestionado en AWS/Azure/GCP. Sin self-host ni air-gapped (NO VERIFICADO para regiones gubernamentales). | n/a |

---

## Lo que todos tienen (tabla minima del mercado)

Lo siguiente aparece en las 5 plataformas segun las paginas leidas (excepto donde se indica). Es lo minimo para ser creible.

| Capacidad | MLflow OSS | Azure ML | SageMaker | Vertex | Databricks |
|---|---|---|---|---|---|
| Tracking de experimentos (params, metricas, artefactos, comparacion UI) | Si | Si (MLflow) | Si (MLflow gestionado + Experiments) | Si (Experiments) | Si (MLflow) |
| Model registry con versiones | Si | Si | Si | Si | Si (UC, alias) |
| Despliegue de modelo a endpoint real-time | Si (basico) | Si | Si | Si | Si |
| Inferencia batch | Si | Si | Si | Si | Si (NO VERIFICADO explicito) |
| Monitoreo de drift de datos y prediccion con alertas | Parcial (solo GenAI) | Si | Si (congelado) | Si (v2 Preview) | Si |
| Pipelines/orquestacion | NO VERIFICADO | Si | Si | Si | Parcial (deployment jobs) |
| Notebooks gestionados + SDK Python + CLI | SDK/CLI | Si | Si | Si | NO VERIFICADO |
| AutoML | No | Si | Si | Si | Si |
| Entrenamiento distribuido en GPU | No (delegado) | Si | Si | Si | Si |
| Feature store | No | Si | Si | Si | Si |
| Hyperparameter tuning gestionado | NO VERIFICADO | Si | NO VERIFICADO | Si (Vizier) | Dentro de AutoML |
| RBAC / permisos finos | Si (3.13+) | Si | Si (IAM) | Si (IAM) | Si (UC) |
| Lineage | Parcial | Si | Si | Si | Si |
| Tracing y evaluacion GenAI/agentes | Si (referencia) | Parcial (preview, prompt flow retirandose) | Via MLflow | Si (eval + Agent Runtime) | Si (MLflow GenAI) |
| Catalogo/serving de modelos fundacionales | Via AI Gateway | Si | Si (JumpStart) | Si | Si |
| Seguridad empresarial de red (VNet/VPC, claves del cliente) | Autogestionada | Si | Si | Si | NO VERIFICADO |

Patron claro del mercado: (1) MLflow es el estandar de facto de tracking, ya que Azure, SageMaker y Databricks lo adoptan o exponen su API. Vertex es la excepcion en lo leido. (2) Todos empujan hacia GenAI/agentes (tracing, evaluacion con jueces LLM, gateway). (3) Gobernanza ligada al catalogo de la nube (UC, IAM, Purview, Knowledge Catalog).

## Diferenciadores

1. MLflow OSS es el unico 100% self-host y libre, con la capa GenAI mas rica de codigo abierto (tracing OTel, prompt registry, jueces, gateway, MCP/skill registry) y cadencia mensual. Carece de feature store, AutoML, orquestacion, monitoreo de drift clasico, notebooks y computo: es una capa, no una plataforma.
2. Databricks: gobernanza unica en Unity Catalog (modelos, features, datos, lineage y permisos) y feature store con online (Lakebase) y streaming sub-segundo; AutoML "glass-box" con notebooks generados.
3. Azure ML: responsible AI mas completo y exportable (dashboard + scorecard PDF con fairness, causal, counterfactual), monitoreo con ventanas lookback y señales de ground truth, endpoints con mirror traffic, Arc/Kubernetes para correr en cualquier sitio. Riesgo: prompt flow se retira en 2027.
4. SageMaker: infraestructura de entrenamiento a gran escala (HyperPod, training plans, recipes), mas opciones de inferencia (serverless, async hasta 1 GB, shadow tests), Ground Truth/A2I para humanos en el bucle. Riesgo: Model Monitor congelado, docs de features con texto 2024.
5. Vertex: BigQuery como feature store y offline, Vizier como servicio independiente, evaluacion GenAI con rubricas adaptativas y Agent Runtime con memoria/sesiones. Riesgo: Explainable AI deprecado, feature store optimizado sunset, monitoring v2 aun en Preview, rebranding a Agent Platform.

Huecos que ninguno cubre bien en lo leido (oportunidad para un producto self-host): despliegue air-gapped/on-prem con todas las capas integradas (solo MLflow OSS y Arc de Azure se acercan), coste transparente y predecible por licencia, monitoreo de drift unificado ML clasico + GenAI en una sola herramienta self-hosted, y explicabilidad que no este deprecada o limitada a sklearn/tabular.

## Limitaciones de esta pasada
- Los resumenes de WebFetch los genera un modelo pequeño: las fechas de releases de MLflow (3.10 a 3.18) y detalles de versiones deben reconfirmarse en https://mlflow.org/releases antes de publicarlas. Algunos nombres de funciones del resumen estaban distorsionados y se omitieron.
- No se leyeron paginas especificas de: SageMaker Pipelines, Feature Store, Clarify, Canvas, HyperPod, JumpStart (solo descripciones generales), Azure registries/pipelines/Prompt flow detalle, Vertex Model Registry/Model Garden/Pipelines detalle de CI-CD, Databricks notebooks/Workflows/Vector Search/fine-tuning. Marcadas NO VERIFICADO.
