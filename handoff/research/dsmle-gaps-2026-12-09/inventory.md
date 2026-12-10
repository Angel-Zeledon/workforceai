# Inventario DS/MLE de mymlflow (PyCaret Studio v2), 2026-12-09

**Alcance.** Código en `pycaret/.worktrees/sv2-int20`, rama `feat/studio-v2-int20`, HEAD `dc771df7`. Es el estado integrado más completo y todavía no está en `main`. Auditoría de solo lectura: se siguieron las cadenas router → servicio → motor/almacenamiento y no se ejecutó nada. Las ramas sin integrar de las olas 8, 9 y 10 se revisaron solo por sus notas de diseño y reportes del ledger (`studio-v2/.superpowers/sdd/2026-11-11-studio-v2`).

**Abreviaturas.**
- `SRV/` = `services/api/pycaret_server/`
- `WEB/` = `apps/web/src/`
- `ENG/` = `packages/engine/pycaret/`
- `SDK/` = `packages/sdk-python/`
- `MCP/` = `packages/mcp-server/mlflow_es_mcp/`

**Estados.**
- **REAL:** funciona de punta a punta.
- **PARTIAL:** funciona pero falta algo; la nota dice qué.
- **UI-ONLY:** hay pantalla, pero el backend es un stub.
- **ABSENT:** no existe.
- **IN-FLIGHT:** está en una rama de las olas 8 a 10 sin integrar.

"Sin UI" quiere decir que el backend es real pero no tiene pantalla.

**Resumen de una línea.** Para quien hace AutoML tabular, mymlflow cubre bien el ciclo completo: datos, entrenamiento, registro, deploy, monitorización y gobernanza. Para un DS/MLE que trabaja con código propio se queda corto. No ejecuta scripts del usuario, los notebooks de producción corren en el navegador sin pycaret, el servidor compatible con MLflow solo cubre el logging básico y no hay GPU usable en la imagen, ni cómputo distribuido, ni feature store, ni deep learning entrenable.

---

## 1. Tracking de experimentos

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Runs desde código (crear, finalizar, estados) | REAL | `SRV/api/tracking.py:242,357`; `SRV/tracking/service.py:291` | `/api/v1/tracking/*` con API key de scope `track`. Se guardan como `Run.source="code"` junto a los runs AutoML. |
| Params y tags | REAL | `SRV/tracking/service.py:388` | Límite de 500 params y 100 tags por run. Los runs AutoML no admiten tags libres. |
| Métricas por step/timestamp (series) | REAL | `SRV/db/models.py:3038`; `SRV/tracking/service.py:577`; `WEB/pages/TrackedRunPage.tsx:142` | Hasta 100k puntos por run, con gráfico por step. |
| Artefactos (subir, listar, descargar) | REAL | `SRV/api/tracking.py:470,541,561` | 50 MB por fichero y 500 MB por run. Los pickles se guardan pero nunca se cargan. |
| Comparar runs | REAL | `SRV/api/tracking.py:761`; `WEB/pages/TrackingCompare.tsx`; `WEB/pages/TrialCompare.tsx` | De 2 a 6 runs de código (diff de params y métricas). Los trials AutoML se comparan de dos en dos. |
| Búsqueda y filtro | PARTIAL | `SRV/api/runs.py:364-400` | Solo texto libre y estado. No hay lenguaje de consulta (`metrics.auc > 0.8`) ni filtro por param o tag. |
| Runs anidados (parent/child) | ABSENT | — | `mlflow.parentRunId` llegaría como un tag más, sin jerarquía. |
| Autologging | ABSENT | — | No hay autolog propio. `mlflow.autolog()` vía el shim registraría params y métricas, pero fallaría al guardar el modelo. |
| Servidor compatible con MLflow (`/api/2.0/mlflow`) | PARTIAL | `SRV/api/tracking_compat.py:1-20,227-367`; montado en `SRV/app.py:577-579` | Implementa 11 endpoints: `experiments/create`, `get-by-name`, `get`; `runs/create`, `get`, `update`, `log-metric`, `log-parameter`, `set-tag`, `log-batch`; `metrics/get-history`. Token Bearer `pck_`. |
| ↳ Endpoints MLflow que faltan | ABSENT | docstring en `SRV/api/tracking_compat.py:15-18` | `runs/search`, `experiments/search`/`update`/`delete`, `runs/delete`/`restore`, el proxy `mlflow-artifacts` (devuelve `artifact_uri=""`, así que `log_artifact` no llega al servidor), `registered-models`/`model-versions`, `logged-models` (MLflow 3) y datasets/inputs. |
| ↳ Probado con el cliente `mlflow` real | ABSENT | `services/api/tests/test_tracking_compat.py:1` | Solo hay tests HTTP sin instalar `mlflow`. La compatibilidad no está validada contra el paquete oficial. |
| Cliente propio de tracking en el SDK | ABSENT | `SDK/mlflow_es/resources.py` | `mlflow_es` no tiene `log_metric` ni `log_param`. Se registra por REST o con el cliente `mlflow` contra el shim. |

## 2. Notebooks y trabajo desde código

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Notebooks JupyterLite (Pyodide, en el navegador) | PARTIAL | `WEB/pages/NotebookEditor.tsx:1-9,130`; `infra/docker/Dockerfile.notebooks:30`; `SRV/api/notebooks.py:427,495` | Funcionan y guardan el `.ipynb` en el servidor. Pero solo traen numpy, pandas, sklearn, matplotlib y scipy: **ni pycaret ni `mlflow_es`**, PyPI bloqueado y datos solo como CSV de hasta 20 MB. |
| Kernel Jupyter real en el servidor | PARTIAL (solo dev) | `SRV/notebooks/docker.py:80-110,149`; `SRV/config.py:1661-1668` | Lanza `docker run scipy-notebook` en `localhost:{port}`, sin proxy. Está prohibido en prod con signup público y monta el mismo `data_dir` para todos los workspaces. |
| Backend de notebooks `local` (el default) | UI-ONLY | `SRV/notebooks/local.py:1-7` | Registra la sesión pero no lanza nada. |
| VS Code / desarrollo remoto | ABSENT | — | — |
| SDK Python `mlflow_es` | REAL | `SDK/mlflow_es/resources.py:98-830` | Cubre auth, workspaces, projects, datasets, experiments, runs (create, wait, leaderboard), models, deployments (predict, batch) y drift. Solo para el flujo AutoML. |
| CLI | PARTIAL | `SRV/cli.py:264-358` | Es para el operador (`serve`, `migrate`, `worker`, `agent`, `doctor`...). No hay CLI para el DS tipo `mlflow runs`. |
| Integración con Git | PARTIAL | `SRV/git/service.py:162-245`; `SRV/api/git_repos.py:215`; `WEB/pages/GitRepositories.tsx` | Solo exporta configs y métricas como YAML/JSON a un repo con PAT. **No clona ni ejecuta código.** |
| Ejecutar un script de entrenamiento propio | ABSENT | `SRV/agents/runner.py:1-8` | Ningún endpoint ejecuta código del usuario. Los compute agents solo corren el motor PyCaret. |
| Traer modelos entrenados fuera (sklearn, XGBoost, PyTorch, TF, HF) | PARTIAL | `SRV/api/tracking.py:596-660`; `SRV/tracking/onnx_model.py:1-15`; `SRV/config.py:1169-1171` | Solo `.onnx` de hasta 25 MB, ejecutado en sandbox. **Apagado por defecto en prod.** Los pickles se rechazan por diseño y no hay flavors de torch, TF ni HF. |
| Model Library | REAL (con matiz) | `SRV/api/model_library.py:1-17`; `SRV/runs/dispatch.py:100-103` | Activa o desactiva modelos del motor y fija params por defecto. No sirve para subir modelos. |
| Exportar el modelo como código | REAL | `SRV/api/runs.py:1160-1215` | Script Python, notebook, joblib, pickle, ONNX, MLflow, bundle y kit. Cubre "sacar el modelo a mi código", pero no "traer mi código". |

## 3. AutoML (PyCaret)

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Clasificación y regresión | REAL | `SRV/runs/orchestrator.py:267-283`; `SRV/runs/dispatch.py:440-452`; `WEB/pages/NewExperiment.tsx:64-84` | Un trial por modelo, más una fila baseline (dummy) que nunca puede ganar. |
| Clustering y anomalías | REAL | `SRV/runs/orchestrator.py:279-281` | Sin ensembles ni calibración. |
| Series temporales, incluida multi-serie | REAL | `SRV/runs/time_series.py`; `SRV/runs/panel.py:1-15`; `WEB/pages/ForecastWorkbench.tsx` | Una serie por SKU o tienda, con tope de series por run. |
| Clasificación de texto | REAL (con matiz) | `SRV/api/text_features.py:1-8`; `infra/models/text/manifest.json` | Embeddings congelados (e5-small, ONNX en CPU) y luego AutoML tabular. No hay fine-tuning. |
| Clasificación de imágenes | REAL (con matiz) | `SRV/images/embedder.py:1-10` | Embeddings DINOv2 congelados y luego un clasificador tabular. |
| Recomendadores y uplift | REAL | `SRV/recsys/engine.py:1-8`; `SRV/uplift/engine.py:1-6` | Implementación propia: ALS/SVD; T- y S-learner con cross-fitting. |
| Leaderboard (compare_models) | REAL | `SRV/runs/plans.py:65-75`; `SRV/runs/leaderboard.py` | Guarda todos los modelos ajustados para verlos, descargarlos o promoverlos. |
| Plan "search" | REAL (el nombre engaña) | `SRV/runs/plans.py:85-115` | No busca hiperparámetros: repite compare sobre variantes de preprocesado. |
| Ensembles: bagging, boosting, blend, stack | REAL | `SRV/api/runs.py:1820-1880`; `SRV/api/ensembles.py:57,69`; `WEB/components/ensembles/EnsembleActions.tsx` | Blend y stack solo para clasificación y regresión, de 2 a 10 miembros. |
| Calibración | REAL | `SRV/api/runs.py:1883-1938`; botón en `WEB/pages/TrialDetail.tsx:545` | Sigmoid o isotonic. |
| Umbral óptimo por coste | REAL | `SRV/api/decision.py:1-10,114-133`; `WEB/components/impact/DecisionPanel.tsx` | Solo binaria. Se puede aplicar como regla sí/no al deployment. |
| Validación cruzada configurable | REAL | `SRV/api/cv_settings.py:40-52` | kfold, stratified, group, stratifiedgroup y time_holdout, de 2 a 20 folds. |
| Holdout y evaluación sobre datos nuevos | REAL | `SRV/runs/same_holdout.py:1-10`; `SRV/api/holdout_evaluations.py:52` | Evaluación síncrona y solo sobre deployments. Ver BACKTEST en la sección 9. |
| Métricas personalizadas | ABSENT | `ENG/core/experiment.py:2758` (`add_metric`) | El motor lo soporta, pero la plataforma no lo expone. |
| XGBoost, LightGBM, CatBoost | REAL | `infra/docker/Dockerfile.api:68` | XGBoost en versión CPU. |

## 4. Deep learning, GPU y cómputo distribuido

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Opción `use_gpu` y cola `gpu` | PARTIAL | `WEB/components/ExperimentConfigForm.tsx:240`; `SRV/runs/dispatch.py:584-593`; `SRV/worker.py:612-621`; `SRV/runtime/gpu.py` | La fontanería existe, pero la imagen es `python:3.13-slim` sin CUDA, con xgboost-cpu y sin cuML. Helm no tiene pool de GPU (`infra/helm/pycaret/values.yaml:68`). Solo sirve con un compute agent en una máquina propia con GPU. |
| Redes neuronales PyTorch y Keras | ABSENT en la imagen | `packages/engine/pyproject.toml` (extras `deep-*`); `ENG/containers/models/classification.py:1630` | Existen en el motor, pero `Dockerfile.api` no instala los extras `deep` ni `text`. |
| Visión o NLP entrenables (fine-tuning) | ABSENT | — | Solo embeddings congelados. |
| Ray, Spark, Dask, Fugue | ABSENT | — | No hay imports en el motor ni en el servidor. |
| Compute agents (cómputo propio) | REAL | `SRV/api/compute_agents.py:188-293`; `SRV/api/agent_protocol.py:87-425`; `WEB/pages/ComputeAgents.tsx` | Se ejecuta `pycaret-server agent` en tu máquina, que hace long-poll. Solo corre el motor PyCaret. |
| Cola de trabajos | REAL | `SRV/worker.py:3,593`; `SRV/runs/queue_redis.py`; `infra/docker/docker-compose.prod.yml:56` | Redis más claim atómico en la BD; colas default, cpu-heavy, gpu, inference, agent y share. Por defecto es in-process (2 hilos). |
| Admin de colas | REAL | `SRV/api/queue_admin.py:45,86,115`; `WEB/pages/QueueAdmin.tsx` | Solo superusuario. |
| Límites de recursos por trabajo | PARTIAL | `SRV/runs/time_limit.py:1-15`; `SRV/config.py:93` | Solo tope de tiempo por trial y por run, más el `mem_limit` del contenedor. No hay CPU ni memoria por trabajo. |
| Spot / preemptible | ABSENT | — | — |
| Entrenamiento multi-nodo o distribuido | ABSENT | `SRV/worker.py:11` | Se escala con N workers, pero cada trial es un solo proceso. |

## 5. Feature engineering y feature store

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| AutoFE (generación automática de features) | REAL | `SRV/api/autofe.py:81-214`; `ENG/steps/autofe_search.py:1-40`; `WEB/components/AutoFeaturePanel.tsx` | Hasta 60 candidatas, medidas con CV sin fuga. Solo clasificación y regresión. |
| Recetas de preparación de datos | REAL | `SRV/api/data_prep.py:87-281`; `SRV/dataprep/recipe.py:24-37`; `WEB/pages/PrepareData.tsx` | join, union, filter, group_by, pivot, compute, dedupe y más. Versionadas y refrescables. |
| Catálogo de pasos del pipeline | REAL | `SRV/api/pipeline_steps.py:11`; `ENG/steps/*.py` | Unos 35 pasos: imputación, encoders, escalado, PCA, selección, fechas, tfidf, etc. |
| Join point-in-time (as-of) | REAL (solo en dataprep) | `SRV/dataprep/engine.py:738,847-869`; `WEB/components/dataprep/StepForms.tsx:193-230` | Con tolerancia y aviso de fuga de futuro. |
| Reutilizar features entre proyectos | PARTIAL | `SRV/api/pipeline_templates.py:1-6,95-186` | Se comparten plantillas de pipeline y datasets derivados. No hay registro de features. |
| Feature store offline u online | ABSENT | — | — |
| Servir features a baja latencia | ABSENT | — | Las features se calculan dentro del pipeline en cada predicción. |

## 6. Gestión de datos

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Subir datasets (CSV, Excel, Parquet, JSON) | REAL | `SRV/api/data_sources.py:104,632-713`; `SRV/config.py:815-820` | Todo se convierte a CSV. Límites: 64 MB, 10M filas y 200M celdas. |
| Importar por URL, galería y copia sintética | REAL | `SRV/api/data_import.py:1-12`; `SRV/datasources/synthetic.py:1` | La copia sintética usa una cópula gaussiana. |
| Versiones de datasets | PARTIAL | `SRV/db/models.py:1943-1993`; `SRV/data_refresh.py:1-24` | Hay número de versión, SHA-256, esquema y diff. Pero solo para fuentes BD/HTTP; una subida es siempre la v1. Se guardan 5 snapshots (máximo 20) y los viejos se borran. **El run guarda la ruta, no la versión ni el hash** (`SRV/runs/dispatch.py:263`). |
| Linaje | PARTIAL | `SRV/runs/dispatch.py:325-355,647-662`; `SRV/api/connections.py:1253,1387`; `SRV/api/deployments.py:756`; `WEB/pages/Lineage.tsx` | Se registran: experimento → run, data source → run, run → trial, run → versión registrada, versión → deployment y fuente → fuente derivada. Falta: la arista apunta a la fuente, no a la versión de datos, y no hay código (commit). Los fallos al escribirla se ignoran. |
| Perfilado | REAL | `SRV/api/data_sources.py:923`; `SRV/api/profile_signals.py:1-25`; `WEB/pages/DataProfile.tsx` | Detecta fuga, balance de clases, columnas duplicadas y da un puntaje de calidad. |
| Calidad de datos (Data Doctor) | REAL | `SRV/data_doctor/checks.py:1-40,973`; `SRV/api/data_doctor.py:116` | Reglas fijas con severidad y arreglos aplicables. Muestra de 100k filas. |
| Reglas de validación del usuario (tipo Great Expectations o pandera) | ABSENT | — | — |
| Chequeo de esquema al refrescar y al predecir | REAL | `SRV/data_refresh.py:72`; `SRV/serving.py:211-227` | Un cambio que rompe queda retenido hasta que una persona lo acepte. |
| Refresco programado | REAL | `SRV/api/data_refresh.py:183,231,302` | — |
| Etiquetado manual | ABSENT | — | — |
| Etiquetado y extracción con LLM | REAL | `SRV/llm_extract/core.py:28`; `WEB/components/LabelExtractPanel.tsx` | Hasta 5000 filas. La confianza es la que se atribuye el propio modelo. Ver LLMCONF. |
| Confianza basada en evidencia y cola de revisión para la extracción LLM | IN-FLIGHT (LLMCONF, ola 9) | `design-llmconf.md` | Bandas alto/medio/bajo, comprobaciones deterministas, segunda lectura y calibración con muestra humana. |
| Métricas de negocio gobernadas (capa semántica) | IN-FLIGHT (METRICS, ola 9) | `design-metrics.md`; `task-metrics-report.md` | Definiciones versionadas y aprobadas para ask-data y drivers. |
| Datos grandes | PARTIAL | `SRV/datasources/tabular_limits.py:50-73` | Todo en pandas en memoria, con tope de 1M filas en SQL. No hay Spark, Dask ni lectura por streaming. |

## 7. Registro de modelos

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Modelos registrados y versiones | REAL | `SRV/api/registry.py:141-296`; `WEB/pages/RegisteredModels.tsx` | Cada versión guarda run/trial, sha256, params, métricas y un puntero inmutable. |
| Stages | REAL | `SRV/api/registry.py:315,342-353` | staging, production y archived, con una sola versión en producción. Promover directamente es solo para admin. |
| Aliases | PARTIAL | `SRV/api/deployments.py:1732-1748` | Solo existe la URL fija "production". No hay aliases propios (`@champion`); los tags son texto libre. |
| Champion/challenger | REAL (en el deployment) | `SRV/challengers.py:1-15`; `WEB/components/deploy/ChallengersPanel.tsx` | No es un stage del registro. |
| Rollback | REAL | `SRV/api/registry.py:459` | — |
| Linaje a datos | PARTIAL | ver sección 6 | Apunta a la fuente de datos, no a su versión. |
| Linaje a código (commit) | ABSENT | `SRV/db/models.py` (sin git_sha) | La reproducibilidad depende del RunConfig guardado. |
| Firma de entrada/salida | PARTIAL | `SRV/api/deployments.py:489-520` | Columnas y fila de ejemplo derivadas del run, y predict las valida. No hay firma explícita en la versión ni esquema de salida. |
| Model card | REAL | `SRV/api/compliance.py:449-475`; `WEB/components/compliance/ModelCardSection.tsx`; `SRV/api/model_report.py:27` | JSON/PDF por deployment y PDF por trial. La página `ModelCard.tsx` es en realidad la de gráficos más el botón de promover. |
| Aprobaciones | REAL | `SRV/api/registry.py:366`; `SRV/model_approvals.py:209`; `WEB/pages/Approvals.tsx` | Promoción con N firmas, más un bloqueo de tráfico hasta aprobar. |
| Exportar el modelo | REAL | `SRV/api/runs.py:1160-1215`; `SRV/exports/kit.py:32`; `SRV/exports/mlflow_export.py` | El formato MLflow es un MLmodel hecho a mano, sin el paquete `mlflow`. ONNX da 422 con XGBoost, LightGBM y CatBoost. |
| Importar modelos de MLflow, HF o W&B | ABSENT | — | — |
| Validación independiente por alguien que no construyó el modelo | IN-FLIGHT (VALIDATOR, ola 10) | `design-validator.md` | Capacidad de validador con regla de independencia y una segunda compuerta antes de promover. |
| Informe de validación (discriminación, calibración por banda, PSI/CSI, sensibilidad) | IN-FLIGHT (VALREPORT, ola 10) | `design-valreport.md` | Informe congelado por versión y re-ejecutable periódicamente. |

## 8. Deployment y serving

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Predicción REST en tiempo real | REAL | `SRV/api/deployments.py:1620`; `SRV/serving.py:1-10` | **Corre dentro del proceso de la API**, con caché en memoria. No hay contenedor de inferencia aparte. |
| `services/deployment-runtime` | ABSENT | `services/deployment-runtime/README.md:3` | Su README dice "stub". |
| Autenticación del endpoint y rate limit | REAL | `SRV/api/deployments.py:1148-1177` | Público o con API key `predict`; límite por IP para anónimos. |
| Batch desde fichero | REAL | `SRV/api/batch_predictions.py:1-12`; `SRV/api/batch_definitions.py` | CSV, Excel o Parquet en segundo plano. |
| Predicciones programadas | REAL | `SRV/pred_schedules/timetable.py:1-20`; `SRV/pred_schedules/delivery.py:1-8` | Entrega por email, webhook o enlace privado. |
| Streaming (Kafka, Kinesis) | ABSENT | — | — |
| Autoscaling | ABSENT en la plataforma | `SRV/exports/serving/templates.py:277,400` | HPA y Knative solo aparecen en el kit exportado. |
| Canary, shadow y A/B | REAL | `SRV/challengers.py:5-11`; `SRV/api/challengers.py:292,414` | Shadow, split % pegajoso, comparación y promoción. |
| Rollback del deployment | REAL | `SRV/api/deployments.py:1005` | — |
| Export ONNX / edge | PARTIAL | `SRV/api/runs.py:1164` | Solo export ONNX, sin runtime edge ni cuantización. |
| Kit de despliegue externo (Docker, ECS, SageMaker, ACA, Cloud Run, k8s) | REAL (como export) | `SRV/exports/kit.py:32` | Genera los artefactos; la plataforma no despliega en esos destinos. |
| "External deployments" | PARTIAL (el nombre engaña) | `SRV/api/external_deployments.py:1-20,205-225` | No publica en SageMaker ni Azure. Solo recibe predicciones y actuals de un modelo alojado fuera, y exige un `trial_id` de la plataforma. |
| SLO de latencia | PARTIAL | `SRV/monitoring/predict_metrics.py:30-44` | Se registra p50/p95 por minuto y se puede alertar, pero no existe un objeto SLO. |
| Predicción de imágenes, formularios públicos y Sheets/Excel | REAL | `SRV/api/image_predict.py:270-299`; `SRV/api/public_forms.py:1-17`; `SRV/api/integrations.py:1-11` | — |
| Reason codes por fila en `/predict` | IN-FLIGHT (REASONCODES, ola 10) | `design-reasoncodes.md` | Tabla de códigos por deployment, contribuciones tipo SHAP y features prohibidas. |

## 9. Monitorización

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Drift de datos | REAL | `SRV/drift_monitor.py:1-47,99-101`; `SRV/api/drift_alerts.py:197-361`; `WEB/components/monitoring/DriftAlertsPanel.tsx` | PSI más Cramér's V/chi² para categóricas, con referencia fija y umbral por feature, programado. **Sin KS ni Wasserstein.** |
| Drift de predicciones (salida) | ABSENT | `SRV/drift_monitor.py:358,731-741` | `prediction_drift_json=None`. |
| Rendimiento con etiquetas que llegan tarde | PARTIAL | `SRV/api/outcomes.py:1-10`; `SRV/action_monitor.py:451-546`; `SRV/api/challengers.py:414`; `WEB/components/monitoring/OutcomesPanel.tsx` | Los actuals alimentan la comparación con el challenger y la precisión por lista. **No hay serie temporal de accuracy ni alerta cuando cae.** |
| Backtest: el modelo frente a datos nuevos etiquetados, con veredicto y drift | IN-FLIGHT (BACKTEST, ola 8) | `design-backtest.md`; `task-backtest-report.md` | Job asíncrono por trial o deployment, también para series temporales. La ronda 3 está en verde. |
| Reglas de alerta | REAL | `SRV/api/monitoring.py:330-380`; `SRV/monitoring/delivery.py:20-37`; `SRV/worker.py:131-160` | Slack, webhook o email. Solo se registran solas latencia, peticiones y tasa de error; el resto hay que enviarlo por POST. Las reglas solo se evalúan si existe un schedule `drift_check`. |
| Explicabilidad en producción | PARTIAL | `SRV/api/whatif.py:284-321` | What-if bajo demanda; `/predict` no devuelve explicaciones. |
| Monitorizar modelos externos con el SDK | REAL | `SDK/monitor/pycaret_monitor/monitor.py:1-11,80-221` | Envío en lotes no bloqueante. Exige que el modelo sea un trial de la plataforma. |
| Monitorizar LLMs | REAL | `SRV/llm_eval/monitor.py:1-8`; `SRV/llm_eval/alerts.py:1-8` | El muestreo está apagado por defecto. |

## 10. Explicabilidad e IA responsable

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Importancia de features y permutation importance | REAL | `SRV/api/plots.py:64-73,626-650` | — |
| SHAP | PARTIAL | `SRV/runs/explain.py:129-166` | Solo global (media de \|SHAP\|), solo modelos de árbol y 200 filas. **No hay SHAP por fila** en el servidor ni en la UI. El motor sí lo tiene (`ENG/core/supervised.py:1414-1468`). |
| PDP / ICE | PARTIAL | `ENG/tasks/classification.py:126-129` | Solo en el motor. Lo más cercano en la UI es la sensibilidad del what-if (ICE de una fila). |
| Razones por fila | REAL (no es SHAP) | `SRV/whatif/engine.py:331-357` | Sustituye cada feature por un valor de referencia y mide el cambio. |
| What-if y contrafactuales | REAL | `SRV/api/whatif.py:225-321`; `SRV/whatif/engine.py` | Búsqueda en rejilla sobre un máximo de 3 features. |
| Métricas de fairness | REAL | `SRV/fairness/metrics.py:26-29,198-264`; `WEB/components/fairness` | Paridad demográfica (regla 4/5), equal opportunity, equalized odds, brechas en regresión y detección de proxies. |
| Mitigación de sesgo | PARTIAL | `SRV/fairness/metrics.py:275-324` | Solo un what-if de umbral por grupo y sugerencias. No hay reweighing ni nada que se aplique al modelo. |
| Fairness en el umbral de decisión, con intervalos de confianza, a lo largo del tiempo y con alertas | IN-FLIGHT (FAIRNESS2, ola 10) | `design-fairness2.md` | AIR, FNR/FPR por grupo con Wilson/Newcombe, columnas protegidas solo para test y schedule `fairness_check`. |
| Análisis de errores por cohortes | PARTIAL | `SRV/api/runs.py:2232-2380`; `SRV/api/image_predict.py:320-449` | Métricas por segmentos de una columna y matriz de confusión de imágenes. No descubre segmentos débiles automáticamente. |
| Informes de modelo en PDF | REAL | `SRV/model_report/__init__.py`; `SRV/api/model_report.py:27` | Plantilla sin LLM y con marca blanca. |

## 11. Pipelines, orquestación y programación

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Pipeline Studio | REAL (lineal) | `SRV/api/pipeline_specs.py:1033,1179,1450`; `SRV/db/models.py:637-680`; `WEB/pages/PipelineStudio.tsx` | Receta lineal de pasos más selección de modelo. Versionado, con fork y diff. **No es un DAG.** |
| Orquestador DAG o flujos de varios pasos | ABSENT | — | — |
| Programador de tareas | REAL (con riesgo) | `SRV/scheduler.py:1-54`; `SRV/api/schedules.py:52-60`; `WEB/pages/Schedules.tsx:51` | APScheduler dentro de la API, cron o intervalo. Tipos: drift, retrain, batch, refresh y deployment_retrain. Solo tiene un `threading.Lock` local, **sin lock de líder**: con varias réplicas de la API los jobs se duplican. |
| Retraining por calendario, campeón contra retador | REAL | `SRV/retraining.py:1-30,246,754`; `SRV/api/retraining.py:1-10` | Mismo holdout, margen del 1 % y compuerta de aprobación. |
| Retraining automático por drift | ABSENT | `SRV/api/drift.py:21`; `SRV/actions/catalog.py:16` | El drift solo recomienda reentrenar o dispara un webhook. |
| Retraining por llegada de datos nuevos | PARTIAL | `SRV/retraining.py:246` | No hay trigger por datos; el retrain programado toma la última versión. |
| Compuertas de promoción | REAL | `SRV/model_approvals.py:1-11`; `SRV/api/model_approvals.py:99-155` | — |
| CI/CD para ML (GitHub Actions, PRs) | ABSENT | — | — |
| Airflow, Prefect o Dagster | ABSENT | — | Solo se puede integrar vía REST o SDK. |

## 12. LLM y GenAI

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Copiloto del producto (dataset, drift, riesgo, pipeline) | REAL | `SRV/llm/router.py:1-14`; `SRV/api/copilot.py:1-20`; `WEB/pages/LLMSettings.tsx` | Es uso interno del producto, no LLMOps para el usuario. |
| Pregunta a tus datos | REAL | `SRV/ask_data/__init__.py:1-5`; `SRV/api/ask_data.py` | El LLM genera un DSL que se ejecuta con pandas propio, nunca código del modelo. |
| Base de conocimiento con citas | REAL | `SRV/api/knowledge.py:1-11`; `SRV/rag/retrieval.py:1`; `SRV/config.py:1043-1057` | BM25 con embeddings densos apagados. Es Q&A interno, no un RAG desplegable. |
| Gateway LLM compatible con OpenAI | REAL (apagado por defecto) | `SRV/llm_endpoints/gateway.py:1-10`; `SRV/llm_endpoints/providers.py:31-45`; `SRV/config.py:1071` | Alias, fallback, presupuesto, rate limit y coste. OpenAI, Anthropic, Gemini, DeepSeek, Ollama, vLLM... |
| Evaluación de LLMs | REAL | `SRV/llm_eval/scoring.py:1-26`; `SRV/llm_eval/judge.py:1-10`; `SRV/api/llm_eval.py:241-522` | 6 checks deterministas, juez LLM consultivo, varios candidatos, coste y latencia. Hasta 200 filas por evaluación. |
| LLM frente a modelos clásicos | REAL | `SRV/llm_vs/__init__.py:1` | Diferencial. |
| Registro y versionado de prompts | PARTIAL | `SRV/llm_eval/models.py:80-92` | Solo el `system_prompt` de cada candidato de evaluación. |
| Tracing con spans (MLflow 3 / OpenTelemetry) | ABSENT | `SRV/llm_endpoints/gateway.py:9` | Solo filas de uso. |
| Constructor de RAG y vector store | ABSENT | `SRV/db/models.py:2982` | Vectores como binario en la BD, con fuerza bruta en numpy. |
| Fine-tuning | ABSENT | — | — |
| Agentes LLM que usan modelos como tools | REAL (sin UI) | `SRV/api/agent_tools.py:173,194` | Más el servidor MCP (sección 17). |

## 13. Búsqueda de hiperparámetros

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Random y grid | REAL | `SRV/tuning_limits.py:13-22`; `ENG/core/supervised.py:528-544` | Los grids demasiado grandes dan 422. |
| Optuna (TPE) | REAL | `ENG/core/optuna_search.py:139-148`; `SRV/tuning_limits.py:26-36`; `SRV/runs/orchestrator.py:1549-1569` | Solo en el paso Algorithms del pipeline: de 1 a 200 trials y timeout. |
| Botón "Tune" de un trial | PARTIAL | `SRV/api/runs.py:1763,1797-1812`; `WEB/pages/TrialDetail.tsx:531` | No se puede elegir el método: siempre random. |
| HyperOpt, Ray Tune | ABSENT | — | — |
| Espacio de búsqueda personalizado | PARTIAL | `WEB/components/AlgorithmTuning.tsx`; `ENG/core/supervised.py:535` | Solo se pueden fijar parámetros. No se editan rangos (`custom_grid` no está expuesto). |
| Sweeps | PARTIAL | `SRV/runs/plans.py:85` | Solo variantes de preprocesado. |
| Paralelismo | PARTIAL | `SRV/runs/orchestrator.py:359` | Entre modelos de un run. Dentro de una búsqueda, solo `n_jobs`. |
| Early stopping / pruning | ABSENT | `ENG/core/optuna_search.py:141` | — |
| Historial y comparación de tuning | REAL | `SRV/api/trials.py:79,114,124`; `WEB/pages/TrialCompare.tsx` | — |

## 14. Reproducibilidad

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Snapshot de configuración por run | REAL | `SRV/runs/dispatch.py:253-293` | `Run.snapshot` inmutable. |
| Seeds | REAL | `WEB/components/TrainingSetupCard.tsx:159` | `session_id`. |
| Hash o versión de datos por run | PARTIAL | `SRV/db/models.py:1943,1981`; `SRV/runs/dispatch.py:195-211,263` | Los datasets tienen hash, pero el run guarda solo la fuente y la ruta. |
| Captura del entorno (pip freeze, conda) | PARTIAL | `SRV/exports/bundle.py:17-22`; `SRV/exports/mlflow_export.py:75-133` | Se genera al exportar con las versiones del servidor de ese momento, no las del entrenamiento. |
| Imagen de contenedor por run | ABSENT | `SRV/api/runs.py:1076-1084` (kit) | El kit Dockerfile es un export, no una imagen registrada. |
| Commit y versión del motor por run | ABSENT | — | Los runs de código solo lo tienen si el cliente manda `mlflow.source.git.commit`. |
| Re-ejecutar un run | PARTIAL | `SRV/api/schedules.py:10-17` | Se puede crear un run nuevo o un retrain, pero no hay "re-run" de un run concreto. |
| Artefactos inmutables con sha256 | REAL | `SRV/runs/orchestrator.py:749,901` | — |

## 15. Colaboración y gobernanza

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Workspaces y proyectos con miembros | REAL | `SRV/api/workspaces.py`; `SRV/api/project_members.py` | — |
| RBAC | PARTIAL | `SRV/api/workspaces.py:207-218`; `SRV/api/project_access.py:52-72`; `SRV/api/connections.py:83` | Hay 8 roles, pero ml_engineer, data_scientist y member se comportan igual. En la práctica son 3 niveles (admin, escritura, lectura) más roles por proyecto. |
| SSO | PARTIAL | `SRV/sso.py:1-26`; `SRV/api/sso.py`; `WEB/pages/WorkspaceSecurity.tsx` | **Solo OIDC, sin SAML** ni SCIM. Además, Google sign-in. |
| 2FA / MFA | ABSENT | — | — |
| API keys con scopes | REAL | `SRV/auth/scopes.py:42`; `SRV/api/api_keys.py:53-58,128-212` | Scopes read, write, predict, admin, llm y track; limitables a un workspace y con caducidad. Sin rotación. |
| Audit log y export | REAL | `SRV/audit.py`; `SRV/audit_export.py:1-6`; `SRV/api/audit.py:190,282-294`; `WEB/pages/AuditLogViewer.tsx` | CSV o NDJSON y retención configurable. Es append-only solo por convención. |
| Aprobaciones | REAL | sección 7 | — |
| Comentarios | PARTIAL | `SRV/api/comments.py:249-364`; `WEB/components/CommentsPanel.tsx` | En experimentos, specs y runs; no en modelos ni deployments. |
| Compartir runs (enlace público) | REAL | `SRV/api/shares.py:213-404` | — |
| Secretos | REAL | `SRV/crypto.py:1-23`; `WEB/pages/Secrets.tsx` | Fernet, sin Vault ni KMS. |
| Transferir la propiedad de un workspace | IN-FLIGHT (WSOWNER, ola 9) | `design-wsowner.md` | — |
| Evidence pack firmado (Ed25519) y audit log a prueba de manipulación | IN-FLIGHT (EVIDENCE, ola 10) | `design-evidence.md` | — |
| Validador independiente / segregación de funciones | IN-FLIGHT (VALIDATOR, ola 10) | `design-validator.md` | — |

## 16. Integraciones

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Postgres y MySQL | REAL | `SRV/datasources/factory.py:41-43,99-107` | Probados en CI contra servidor real. |
| Snowflake, BigQuery, Redshift, SQL Server, Oracle | PARTIAL | `SRV/datasources/factory.py:39-61`; `SRV/datasources/snowflake_driver.py:41,120,200` | Usan las librerías oficiales, pero están marcados como experimentales y nunca se probaron contra el servicio real. Las dependencias son opcionales. |
| Databricks | ABSENT | — | — |
| S3, GCS o Azure Blob como fuente de datos | ABSENT | `SRV/storage/s3.py` (solo artefactos internos) | La UI promete conectores S3 (`WEB/i18n/locales/es/admin.json:26`) que no existen. |
| API HTTP/JSON genérica | REAL (experimental) | `SRV/datasources/http_driver.py:1-20` | — |
| HubSpot, Shopify, WooCommerce | REAL (experimental) | `SRV/api/connections.py:752,817,947` | Fuente más escritura de vuelta, esta sin UI. |
| Escritura gobernada al CRM (opt-out, regla, grupo de control) | IN-FLIGHT (CRMSYNC, ola 8) | `design-crmsync.md` | — |
| Klaviyo (fuente y destino) y Holded (fuente) | IN-FLIGHT (KLAVIYO, ola 9) | `design-klaviyo.md`; `task-klaviyo-report.md` | Holded no está verificado. |
| Google Sheets como fuente | ABSENT | — | Solo un CSV público vía URL. Para consumir predicciones, Sheets y Excel son REAL. |
| MLflow: logging | PARTIAL | `SRV/api/tracking_compat.py` | Ver sección 1. |
| MLflow: exportar modelos | REAL | `SRV/exports/mlflow_export.py` | — |
| MLflow: importar modelos | ABSENT | — | — |
| Weights & Biases y Hugging Face Hub | ABSENT | — | — |
| Notificaciones | REAL | `SRV/actions/destinations.py:25-30`; `SRV/mailer.py:1-6`; `SRV/webhooks.py:1` | Slack, Telegram, email, Zapier, Make, n8n y webhook HMAC. No hay Teams ni Discord. |
| Git | PARTIAL | `SRV/git/exporter.py:1-25` | Solo exporta. |

## 17. APIs, SDK y MCP

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| REST API | REAL | `SRV/api/` (~608 rutas en ~101 routers) | — |
| OpenAPI y documentación | REAL | `SRV/openapi.py:28-29` | `/api/docs`, `/api/redoc` y `/api/v1/openapi.json`. |
| API keys y scopes | REAL | sección 15 | El README del SDK está desactualizado: dice que la key por defecto tiene read+write+predict y omite los scopes `track` y `llm` (`SDK/README.md:25`). |
| SDK Python | REAL | `SDK/mlflow_es`; `SDK/monitor/pycaret_monitor`; `SDK/pycaret_client` | `mlflow_es` cubre el flujo AutoML; `pycaret_monitor`, la ingesta de predicciones; `pycaret_client` es un alias obsoleto. **No hay SDK de tracking.** |
| Servidor MCP | REAL | `MCP/server.py:440-1434`; `MCP/devpath.py:216,419,505`; `SRV/mcp_gate.py`; `SRV/config.py:958` | stdio o HTTP `/mcp`, este apagado por defecto. Unas 30 tools: datos, entrenamiento, leaderboard, registro, despliegue, predict, schedules, drift, fairness, uplift, `quick_train`, `deploy_best`. Las acciones costosas piden `confirm`. Ninguna toca tracking ni notebooks. |
| Webhooks | REAL | `SRV/api/webhooks.py:40-52,149-256`; `WEB/pages/Webhooks.tsx` | HMAC con reintentos. Los runs de código no emiten eventos. |
| Protocolo de compute agents | REAL | `SRV/api/agent_protocol.py:1-13` | — |

## 18. Coste y recursos

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Cuotas por plan (datasets, almacenamiento, trials concurrentes, runs por día, minutos, GPU) | REAL | `SRV/config.py:70-129,151-260`; `SRV/billing/plans.py:59-70,448-462`; `WEB/pages/UsagePlan.tsx:56` | Devuelven 402 o 429. |
| Contabilidad de uso por trabajo | PARTIAL | `SRV/billing/account_limits.py:216-245` | Solo tiempo de pared por workspace y mes. No mide CPU, memoria ni GPU. |
| Coste en dinero por run, modelo o workspace (ML) | ABSENT | — | Solo hay coste en dinero para LLMs (`SRV/llm_endpoints/*`, `SRV/llm_vs/estimate.py`). |
| Presupuestos y alertas de coste | ABSENT (ML); REAL (LLM) | `SRV/llm_endpoints/models.py:50-77` | — |
| Apagado por inactividad / escalar a cero | ABSENT | — | — |
| Facturación (Stripe, Onvo) | REAL, inactiva | `SRV/api/billing.py:311-787` | Coherente con el modelo de venta de licencia. |

## 19. Autoalojamiento de la plataforma

| Capacidad | Estado | Evidencia | Notas |
|---|---|---|---|
| Docker Compose de producción | REAL | `infra/docker/docker-compose.prod.yml:114-421`; `infra/install/templates/docker-compose.yml:50-149` | postgres, redis, migrate, api, worker, web, caddy, onnx-sandbox y notebooks. |
| Postgres y almacenamiento S3 | REAL | `infra/docker/docker-compose.s3.yml:1-12` | SQLite para dev. |
| Kubernetes con Helm | PARTIAL | `infra/helm/pycaret/templates/*`; `infra/helm/README.md:3` | El README dice "stub". Faltan el job de migración, el onnx-sandbox, HPA y el pool de GPU. |
| Terraform (AWS, Azure, GCP) | ABSENT | `infra/terraform/*/README.md` | Solo READMEs. |
| Instalación air-gapped | REAL | `infra/install/make-bundle.sh:1-22`; `infra/install/mlflowctl.sh:20` | Bundle offline con checksums y `upgrade --from-bundle`. |
| Backups y restauración | REAL | `infra/install/mlflowctl.sh:21-23,64-94`; `SRV/api/backup.py:1-30`; `WEB/components/BackupRestoreCard.tsx` | — |
| Workers separados | REAL | `SRV/worker.py:1-17`; `infra/helm/pycaret/templates/worker-deployment.yaml` | — |
| Alta disponibilidad / varias réplicas de la API | PARTIAL (riesgo) | `SRV/scheduler.py:41-54`; `SRV/app.py:204-212` | El scheduler corre en cada réplica sin lock de líder. Helm define 2 réplicas, así que los jobs se duplicarían. La inferencia también vive en la API. |
| Upgrades y migraciones | REAL | `SRV/migrations/versions/` (69 ficheros); `infra/install/mlflowctl.sh:19` | — |
| Página de estado pública | REAL (básica) | `SRV/status_page.py`; `SRV/api/public_status.py`; `WEB/pages/StatusPage.tsx` | — |
| Página de estado: degradado, latencia, incidentes | IN-FLIGHT (STATUSPAGE, ola 8) | `design-statuspage.md`; `task-statuspage-report.md` | — |

---

## Trabajo en curso (ramas sin integrar en int20)

| Ola | Rama | Qué aporta | Relevancia DS/MLE |
|---|---|---|---|
| 8 | ONBOARD | Inicio guiado por una pregunta de negocio (pymes) | Baja: va dirigido a usuarios de negocio. |
| 8 | BACKTEST | Comprobar un modelo con datos nuevos etiquetados: veredicto, ruido, drift, también series temporales | **Alta**: cubre en parte "rendimiento con etiquetas tardías". |
| 8 | CRMSYNC | Escritura gobernada a HubSpot, Shopify y Woo | Baja. |
| 8 | STATUSPAGE | Estado por componente, latencia e incidentes | Baja/media (señal de confianza para el comprador). |
| 9 | METRICS | Capa semántica de métricas gobernadas | Media. |
| 9 | LLMCONF | Confianza basada en evidencia y cola de revisión para la extracción LLM | Media. |
| 9 | WSOWNER | Transferencia de propiedad del workspace | Baja. |
| 9 | KLAVIYO | Conector Klaviyo (fuente y destino) y Holded | Baja. |
| 9 | ~~STOREBOARD~~ | Descartada por el owner el 2026-12-09 | — |
| 10 | VALREPORT | Informe de validación y monitorización (discriminación, calibración, PSI/CSI) | **Alta** (model risk). |
| 10 | VALIDATOR | Validador independiente con regla de independencia | Media/alta (gobernanza). |
| 10 | REASONCODES | Reason codes por fila (contribuciones tipo SHAP) | **Alta**: cubre en parte "SHAP por fila en prod". |
| 10 | FAIRNESS2 | Fairness en el umbral, con intervalos de confianza, en el tiempo y con alertas | Alta. |
| 10 | EVIDENCE | Evidence pack firmado y audit log a prueba de manipulación | Media/alta (gobernanza). |

## Nombres o textos que prometen más de lo que hay

- `mlflow_es` (SDK) no es MLflow ni registra experimentos.
- `/api/2.0/mlflow` solo cubre el logging básico y no está probado con el cliente oficial.
- "Notebooks" en prod son JupyterLite sin pycaret.
- "Git repositories" solo exporta.
- "Model Library" no permite subir modelos.
- "External deployments" no despliega en nubes; solo monitoriza.
- `services/deployment-runtime` es un stub.
- El plan "search" no es búsqueda de hiperparámetros.
- El hub "Object storage / S3" de la UI promete conectores S3 que no existen.
- La página `ModelCard.tsx` no es la model card.
- El Helm chart se describe a sí mismo como stub.
- `SRV/agents/` es cómputo propio, no agentes LLM.
- `SRV/drivers/` es análisis de "key drivers", no drivers de base de datos.

## Nota de verificación

Los cuatro barridos paralelos discreparon en un punto: si el linaje une los datos con el run. Se comprobó a mano en `SRV/runs/dispatch.py:325-355`: la arista `data_source → run` (`trained_on`) **sí se escribe**, pero apunta a la fuente y no a la versión de datos. También se confirmó a mano que el scheduler no tiene lock entre procesos (`SRV/scheduler.py:43`, solo un `threading.Lock`) y la lista de endpoints de `tracking_compat.py`.
