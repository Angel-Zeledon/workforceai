/**
 * Capability groups shown on the landing page (title + summary) and on the
 * Features page (every bullet and the docs links). English is the source.
 * Only describe what the product does; docs links must be real pages under
 * content/docs/en (checked by `npm run build` through the docs loader).
 */
import type { Locale } from './i18n';

type L10n = { en: string; es: string };
type L10nList = { en: readonly string[]; es: readonly string[] };

export type CapabilityIcon =
  | 'tracking'
  | 'notebooks'
  | 'automl'
  | 'deep'
  | 'hpo'
  | 'data'
  | 'registry'
  | 'serving'
  | 'monitoring'
  | 'pipelines'
  | 'genai'
  | 'scale'
  | 'security';

export interface CapabilityGroup {
  id: string;
  icon: CapabilityIcon;
  title: L10n;
  summary: L10n;
  bullets: L10nList;
  docs: ReadonlyArray<{ slug: string; label: L10n }>;
}

export const CAPABILITY_GROUPS: readonly CapabilityGroup[] = [
  {
    id: 'tracking',
    icon: 'tracking',
    title: { en: 'Experiment tracking', es: 'Seguimiento de experimentos' },
    summary: {
      en: 'Log runs from your own code, search and compare them, and keep every result next to the models you train in the app.',
      es: 'Registra ejecuciones desde tu propio código, búscalas y compáralas, y guarda cada resultado junto a los modelos que entrenas en la app.',
    },
    bullets: {
      en: [
        'Python client and command line to log parameters, metrics, files and models, with automatic logging for common libraries',
        'Nested runs, notes, tags, soft delete and restore, and a search language over metrics, parameters, tags and datasets',
        'Compare 2 to 20 runs, preview artifacts (images, tables, JSON, text) and link each run to the dataset version it used',
        'Reports with charts, tables and parameter diffs, exported as self-contained HTML or PDF',
        'Compatible with clients that speak the MLflow REST protocol: point the tracking address at your server and use an API key',
        'Import runs and registry metadata from a server that speaks that protocol, or from a Weights & Biases export',
        'Reproducibility record for every run (data fingerprint, code version, packages, seeds), an environment lock to download, and a Reproduce action that repeats the run and explains any difference',
      ],
      es: [
        'Cliente de Python y línea de comandos para registrar parámetros, métricas, archivos y modelos, con registro automático para las bibliotecas habituales',
        'Ejecuciones anidadas, notas, etiquetas, borrado suave y restauración, y un lenguaje de búsqueda sobre métricas, parámetros, etiquetas y datasets',
        'Compara de 2 a 20 ejecuciones, previsualiza artefactos (imágenes, tablas, JSON, texto) y enlaza cada ejecución con la versión del dataset que usó',
        'Informes con gráficos, tablas y diferencias de parámetros, exportados como HTML autónomo o PDF',
        'Compatible con clientes que hablan el protocolo REST de MLflow: apunta la dirección de seguimiento a tu servidor y usa una clave de API',
        'Importa ejecuciones y metadatos del registro desde un servidor que habla ese protocolo, o desde una exportación de Weights & Biases',
        'Registro de reproducibilidad de cada ejecución (huella de los datos, versión del código, paquetes, semillas), un bloqueo de entorno descargable y una acción Reproducir que repite la ejecución y explica cualquier diferencia',
      ],
    },
    docs: [
      { slug: 'api/track-experiments', label: { en: 'Track experiments from your code', es: 'Seguimiento desde tu código' } },
      { slug: 'api/mlflow-protocol', label: { en: 'MLflow REST protocol clients', es: 'Clientes del protocolo REST de MLflow' } },
      { slug: 'guides/runs/reports', label: { en: 'Reports', es: 'Informes' } },
      { slug: 'guides/runs/import-runs', label: { en: 'Import runs', es: 'Importar ejecuciones' } },
    ],
  },
  {
    id: 'notebooks',
    icon: 'notebooks',
    title: { en: 'Notebooks and code jobs', es: 'Notebooks y trabajos de código' },
    summary: {
      en: 'Real Jupyter servers on your own compute, and training jobs that run your scripts with the environment and hardware you ask for.',
      es: 'Servidores Jupyter reales en tu propio cómputo, y trabajos de entrenamiento que ejecutan tus scripts con el entorno y el hardware que pidas.',
    },
    bullets: {
      en: [
        'One notebook server per user and workspace on your compute agents, in sizes from small to GPU, with idle shutdown and a persistent home folder',
        'Notebooks arrive already signed in to tracking: no keys to paste',
        'Immutable notebook versions with diff and restore, and git push and pull',
        'Parameterized notebook runs, on demand or on a schedule, with the output saved',
        'Custom training jobs from a git repository or an uploaded archive: command, inputs, hyperparameters, secrets, retries and timeout',
        'Versioned environments (pip, conda or container image), live logs, cancel and retry',
      ],
      es: [
        'Un servidor de notebooks por usuario y espacio de trabajo en tus agentes de cómputo, en tamaños desde pequeño hasta GPU, con apagado por inactividad y carpeta personal persistente',
        'Los notebooks llegan con la sesión de seguimiento ya iniciada: sin claves que pegar',
        'Versiones inmutables de notebooks con diferencias y restauración, y push y pull de git',
        'Ejecuciones parametrizadas de notebooks, a demanda o programadas, con la salida guardada',
        'Trabajos de entrenamiento propios desde un repositorio git o un archivo subido: comando, entradas, hiperparámetros, secretos, reintentos y tiempo límite',
        'Entornos versionados (pip, conda o imagen de contenedor), registros en vivo, cancelar y reintentar',
      ],
    },
    docs: [
      { slug: 'guides/notebooks-and-analyses', label: { en: 'Notebooks', es: 'Notebooks' } },
      { slug: 'training/custom-jobs', label: { en: 'Custom training jobs', es: 'Trabajos de entrenamiento propios' } },
      { slug: 'training/environments', label: { en: 'Environments', es: 'Entornos' } },
    ],
  },
  {
    id: 'automl',
    icon: 'automl',
    title: { en: 'AutoML', es: 'AutoML' },
    summary: {
      en: 'Let the platform search algorithms and settings within a budget you set, then read why each candidate won.',
      es: 'Deja que la plataforma busque algoritmos y ajustes dentro de un presupuesto que tú fijas, y lee por qué ganó cada candidato.',
    },
    bullets: {
      en: [
        'Quick, Autopilot, Comprehensive and Manual modes, with a cap on models and minutes and early stopping',
        'Classification, regression, clustering, anomaly detection and time series',
        'A search log and a leaderboard with accuracy, training time, latency and size, with recommendations for most accurate, fast and accurate, and easiest to deploy',
        'A blueprint view of each fitted pipeline, and side-by-side comparison of candidates',
        'Rare-class handling: class weights, oversampling, SMOTE-style sampling or undersampling, applied only to the training part of each fold',
        'Extra feature steps: out-of-fold target encoding, lags and rolling statistics, stability selection',
        'Time-series backtests with rolling origin and prediction intervals',
      ],
      es: [
        'Modos Rápido, Autopilot, Completo y Manual, con tope de modelos y minutos y parada anticipada',
        'Clasificación, regresión, clustering, detección de anomalías y series temporales',
        'Un registro de la búsqueda y un ranking con precisión, tiempo de entrenamiento, latencia y tamaño, con recomendaciones de más preciso, rápido y preciso, y más fácil de desplegar',
        'Una vista de plano de cada pipeline ajustado y comparación lado a lado de candidatos',
        'Manejo de clases raras: pesos de clase, sobremuestreo, muestreo tipo SMOTE o submuestreo, aplicados solo a la parte de entrenamiento de cada partición',
        'Pasos de variables extra: codificación del objetivo fuera de muestra, rezagos y estadísticas móviles, selección por estabilidad',
        'Backtests de series temporales con origen móvil e intervalos de predicción',
      ],
    },
    docs: [
      { slug: 'guides/runs/improve-a-model', label: { en: 'Improve a model', es: 'Mejorar un modelo' } },
      { slug: 'concepts/runs-and-model-candidates', label: { en: 'Runs and model candidates', es: 'Ejecuciones y candidatos' } },
      { slug: 'tasks/time-series', label: { en: 'Time series', es: 'Series temporales' } },
    ],
  },
  {
    id: 'deep',
    icon: 'deep',
    title: { en: 'Deep learning and GPU', es: 'Deep learning y GPU' },
    summary: {
      en: 'Train with PyTorch, TensorFlow or Hugging Face on GPU agents, bring models trained elsewhere, and fine-tune foundation models.',
      es: 'Entrena con PyTorch, TensorFlow o Hugging Face en agentes con GPU, trae modelos entrenados en otro sitio y ajusta modelos fundacionales.',
    },
    bullets: {
      en: [
        'Jobs request CPU, memory and GPUs, and land on your agents that can run them',
        'Multi-GPU and multi-node training with torchrun',
        'A model package format for PyTorch, TensorFlow, Hugging Face, XGBoost, LightGBM, CatBoost, scikit-learn, ONNX and plain Python',
        'Import pickle, TorchScript, Keras, ONNX and native booster files into the registry; packages are never loaded on the API server',
        'Serve a package from an agent over REST, or score a file in batch',
        'Fine-tuning: LLM LoRA and QLoRA, text classification and entity recognition on your GPUs, or provider-hosted jobs, with base against tuned scored on the same held-out rows',
        'A catalog of open foundation models with license level and memory needs',
      ],
      es: [
        'Los trabajos piden CPU, memoria y GPU, y se asignan a tus agentes que pueden ejecutarlos',
        'Entrenamiento multi-GPU y multinodo con torchrun',
        'Un formato de paquete de modelo para PyTorch, TensorFlow, Hugging Face, XGBoost, LightGBM, CatBoost, scikit-learn, ONNX y Python puro',
        'Importa archivos pickle, TorchScript, Keras, ONNX y de boosters nativos al registro; los paquetes nunca se cargan en el servidor de la API',
        'Sirve un paquete desde un agente por REST, o puntúa un archivo por lotes',
        'Ajuste fino: LoRA y QLoRA de LLM, clasificación de texto y reconocimiento de entidades en tus GPU, o trabajos alojados por un proveedor, con modelo base frente a ajustado puntuados sobre las mismas filas reservadas',
        'Un catálogo de modelos fundacionales abiertos con nivel de licencia y necesidades de memoria',
      ],
    },
    docs: [
      { slug: 'training/distributed', label: { en: 'Distributed training', es: 'Entrenamiento distribuido' } },
      { slug: 'training/model-packages', label: { en: 'Model packages', es: 'Paquetes de modelo' } },
      { slug: 'api/finetune', label: { en: 'Fine-tuning', es: 'Ajuste fino' } },
    ],
  },
  {
    id: 'hpo',
    icon: 'hpo',
    title: { en: 'Hyperparameter optimization', es: 'Optimización de hiperparámetros' },
    summary: {
      en: 'Studies that search settings with smart samplers, stop weak trials early and show what mattered.',
      es: 'Estudios que buscan ajustes con muestreadores inteligentes, detienen pronto los intentos débiles y muestran qué importó.',
    },
    bullets: {
      en: [
        'Random, grid, Bayesian (TPE) and CMA-ES search',
        'Early stopping with median, percentile, ASHA, Hyperband or threshold rules',
        'Search spaces with log scales, steps and conditional settings',
        'Up to three goals with a Pareto front, and limits on training time, latency and model size',
        'Run trials in parallel, resume a study, and train the best settings as a new model',
        'Charts for progress, learning curves, parallel coordinates and setting importance',
        'A Python loop to optimize your own training function against a study',
      ],
      es: [
        'Búsqueda aleatoria, en rejilla, bayesiana (TPE) y CMA-ES',
        'Parada anticipada con reglas de mediana, percentil, ASHA, Hyperband o umbral',
        'Espacios de búsqueda con escalas logarítmicas, pasos y ajustes condicionales',
        'Hasta tres objetivos con frente de Pareto, y límites de tiempo de entrenamiento, latencia y tamaño del modelo',
        'Ejecuta intentos en paralelo, reanuda un estudio y entrena los mejores ajustes como un modelo nuevo',
        'Gráficos de progreso, curvas de aprendizaje, coordenadas paralelas e importancia de los ajustes',
        'Un bucle de Python para optimizar tu propia función de entrenamiento contra un estudio',
      ],
    },
    docs: [
      { slug: 'modeling/hyperparameters', label: { en: 'Hyperparameters', es: 'Hiperparámetros' } },
      { slug: 'guides/runs/improve-a-model', label: { en: 'Improve a model', es: 'Mejorar un modelo' } },
    ],
  },
  {
    id: 'data',
    icon: 'data',
    title: { en: 'Feature store and data quality', es: 'Feature store y calidad de datos' },
    summary: {
      en: 'Reusable features with point-in-time joins, checks that gate your pipelines, immutable dataset versions and lineage you can query.',
      es: 'Variables reutilizables con uniones en el tiempo correcto, validaciones que controlan tus pipelines, versiones inmutables de datasets y un linaje que puedes consultar.',
    },
    bullets: {
      en: [
        'Feature views with entity keys, event time and a lookback, versioned when their definition changes',
        'Point-in-time training sets that never use a value from after the label',
        'An online store refreshed on a schedule, read at prediction time by entity key, with freshness, statistics and drift per feature',
        'Validation suites with 10 rule types, suggested from a profile, that warn or block at ingest, refresh, training, batch scoring and schedules',
        'Immutable dataset versions with a diff of schema, statistics and rows',
        'A lineage graph from source to dataset, run, model and deployment, with impact analysis',
        'Labeling projects with review, agreement between labelers and active learning',
      ],
      es: [
        'Vistas de variables con claves de entidad, tiempo del evento y ventana de retrospectiva, versionadas cuando cambia su definición',
        'Conjuntos de entrenamiento en el tiempo correcto que nunca usan un valor posterior a la etiqueta',
        'Un almacén en línea actualizado por programación, leído al predecir por clave de entidad, con frescura, estadísticas y deriva por variable',
        'Suites de validación con 10 tipos de regla, sugeridas desde un perfil, que avisan o bloquean al ingresar datos, actualizar, entrenar, puntuar por lotes y en programaciones',
        'Versiones inmutables de datasets con diferencias de esquema, estadísticas y filas',
        'Un grafo de linaje desde la fuente hasta el dataset, la ejecución, el modelo y el despliegue, con análisis de impacto',
        'Proyectos de etiquetado con revisión, acuerdo entre etiquetadores y aprendizaje activo',
      ],
    },
    docs: [
      { slug: 'guides/data/feature-store', label: { en: 'Feature store', es: 'Feature store' } },
      { slug: 'guides/data/data-quality', label: { en: 'Data quality', es: 'Calidad de datos' } },
      { slug: 'guides/data/labeling', label: { en: 'Labeling', es: 'Etiquetado' } },
    ],
  },
  {
    id: 'registry',
    icon: 'registry',
    title: { en: 'Registry and governance', es: 'Registro y gobierno' },
    summary: {
      en: 'Versioned models with aliases and approvals, independent validation, and a signed evidence pack for audits.',
      es: 'Modelos versionados con alias y aprobaciones, validación independiente y un paquete de evidencia firmado para auditorías.',
    },
    bullets: {
      en: [
        'Registered models with immutable versions, aliases, stages, tags and links to the run and data behind each version',
        'Approvals before a model reaches production',
        'Independent validation: a validator who is not the builder raises findings, the builder answers, and the decision is recorded; deployment can require it',
        'A validation report with traffic-light tests such as AUC and Gini, KS, calibration, population stability and segment weakness',
        'An evidence pack per deployment: a signed ZIP with the model identity, data, fairness, approvals, drift and audit entries',
        'A tamper-evident audit log that you can verify',
      ],
      es: [
        'Modelos registrados con versiones inmutables, alias, etapas, etiquetas y enlaces a la ejecución y los datos de cada versión',
        'Aprobaciones antes de que un modelo llegue a producción',
        'Validación independiente: quien valida no es quien construyó, plantea hallazgos, quien construyó responde y la decisión queda registrada; el despliegue puede exigirla',
        'Un informe de validación con pruebas tipo semáforo como AUC y Gini, KS, calibración, estabilidad de la población y debilidad por segmento',
        'Un paquete de evidencia por despliegue: un ZIP firmado con la identidad del modelo, datos, equidad, aprobaciones, deriva y entradas de auditoría',
        'Un registro de auditoría a prueba de manipulaciones que puedes verificar',
      ],
    },
    docs: [
      { slug: 'guides/models/registry', label: { en: 'Model registry', es: 'Registro de modelos' } },
      { slug: 'guides/deployments/model-approvals', label: { en: 'Model approvals', es: 'Aprobaciones de modelos' } },
      { slug: 'model-validation/independent-validation', label: { en: 'Independent validation', es: 'Validación independiente' } },
      { slug: 'model-validation/evidence-pack', label: { en: 'Evidence pack', es: 'Paquete de evidencia' } },
    ],
  },
  {
    id: 'serving',
    icon: 'serving',
    title: { en: 'Deployment and serving', es: 'Despliegue y servicio' },
    summary: {
      en: 'Versioned endpoints, dedicated runtimes, safe rollouts, asynchronous and streaming prediction, and service levels you can measure.',
      es: 'Endpoints versionados, entornos de ejecución dedicados, despliegues graduales seguros, predicción asíncrona y en flujo, y niveles de servicio que puedes medir.',
    },
    bullets: {
      en: [
        'REST endpoints for each deployment, with rollback to an earlier version and predict-only API keys',
        'A standalone serving runtime with dynamic batching and several models loaded at once, that you can scale on Kubernetes',
        'Canary rollouts that roll back automatically on error rate or latency, and blue/green switches with verification',
        'Challengers and shadow traffic before a switch',
        'Asynchronous prediction with signed callbacks, and consumers for Redis Streams and Kafka',
        'p95 latency and error-rate objectives with alerts, and built-in load tests',
        'Generated Kubernetes manifests (autoscaling, scale to zero, GPU) and Compose files',
        'Batch and scheduled predictions',
      ],
      es: [
        'Endpoints REST por despliegue, con reversión a una versión anterior y claves de API que solo pueden predecir',
        'Un entorno de servicio independiente con agrupación dinámica de peticiones y varios modelos cargados a la vez, que puedes escalar en Kubernetes',
        'Despliegues canario que revierten solos según la tasa de errores o la latencia, y cambios azul/verde con verificación',
        'Retadores y tráfico en sombra antes de cambiar',
        'Predicción asíncrona con callbacks firmados, y consumidores de Redis Streams y Kafka',
        'Objetivos de latencia p95 y tasa de errores con alertas, y pruebas de carga integradas',
        'Manifiestos de Kubernetes generados (autoescalado, escala a cero, GPU) y archivos de Compose',
        'Predicciones por lotes y programadas',
      ],
    },
    docs: [
      { slug: 'guides/deployments/deploy-and-test', label: { en: 'Deploy and test', es: 'Desplegar y probar' } },
      { slug: 'guides/deployments/serving-runtimes', label: { en: 'Serving runtimes', es: 'Entornos de servicio' } },
      { slug: 'guides/deployments/rollouts', label: { en: 'Rollouts', es: 'Despliegues graduales' } },
      { slug: 'guides/deployments/fleet-operations', label: { en: 'Fleet operations', es: 'Operación de la flota' } },
      { slug: 'guides/deployments/async-and-streaming', label: { en: 'Async and streaming', es: 'Asíncrono y en flujo' } },
    ],
  },
  {
    id: 'monitoring',
    icon: 'monitoring',
    title: { en: 'Monitoring and responsible AI', es: 'Monitorización e IA responsable' },
    summary: {
      en: 'Watch live models in windows, join late labels, explain predictions and check fairness where the decision is made.',
      es: 'Vigila los modelos en producción por ventanas, une las etiquetas tardías, explica las predicciones y revisa la equidad donde se toma la decisión.',
    },
    bullets: {
      en: [
        'Hourly, daily or weekly windows against the training data or a reference window',
        'Drift (PSI and Jensen-Shannon), data quality, prediction drift and attribution drift',
        'Ground truth joined by prediction id, with metrics marked final, provisional or insufficient while labels arrive',
        'Custom metrics from a safe formula, segments, alerts with hysteresis, webhooks and a retraining hook',
        'Explanations: Shapley values, partial dependence and ICE, also on a sample of production predictions',
        'Error analysis by cohort, counterfactuals with constraints, and a scorecard as JSON or PDF',
        'Fairness at the decision: approval rates by group, the four-fifths ratio, confidence intervals and scheduled checks',
        'Reason codes for adverse decisions, with a printable notice in English and Spanish',
      ],
      es: [
        'Ventanas por hora, día o semana frente a los datos de entrenamiento o a una ventana de referencia',
        'Deriva (PSI y Jensen-Shannon), calidad de datos, deriva de predicciones y deriva de atribuciones',
        'Verdad terreno unida por id de predicción, con métricas marcadas como finales, provisionales o insuficientes mientras llegan las etiquetas',
        'Métricas propias desde una fórmula segura, segmentos, alertas con histéresis, webhooks y un gancho de reentrenamiento',
        'Explicaciones: valores de Shapley, dependencia parcial e ICE, también sobre una muestra de predicciones en producción',
        'Análisis de errores por cohorte, contrafactuales con restricciones y una ficha en JSON o PDF',
        'Equidad en la decisión: tasas de aprobación por grupo, la razón de cuatro quintos, intervalos de confianza y revisiones programadas',
        'Códigos de motivo para decisiones adversas, con un aviso imprimible en inglés y español',
      ],
    },
    docs: [
      { slug: 'guides/deployments/model-monitoring', label: { en: 'Model monitoring', es: 'Monitorización de modelos' } },
      { slug: 'guides/models/responsible-ai', label: { en: 'Responsible AI', es: 'IA responsable' } },
      { slug: 'model-validation/fairness-at-the-decision', label: { en: 'Fairness at the decision', es: 'Equidad en la decisión' } },
      { slug: 'model-validation/reason-codes', label: { en: 'Reason codes', es: 'Códigos de motivo' } },
    ],
  },
  {
    id: 'pipelines',
    icon: 'pipelines',
    title: { en: 'Pipelines', es: 'Pipelines' },
    summary: {
      en: 'Workflows of steps that refresh data, validate, train, compare with the live model, ask for approval and deploy.',
      es: 'Flujos de pasos que actualizan datos, validan, entrenan, comparan con el modelo en producción, piden aprobación y despliegan.',
    },
    bullets: {
      en: [
        'Steps that run in order or in parallel, with conditions, fan-out over a list, retries, timeouts and caching',
        'Built-in steps for data load, validation, training, evaluation against the live model, registration, approval, deployment, batch prediction and notifications',
        'Triggers: by hand, on a schedule, when new data arrives, on a drift alert, from a webhook or on a git push',
        'Immutable pipeline versions, run history with logs, and rerun from a failed step',
        'Define pipelines in the visual editor, in YAML or in Python, and run them from a command line or CI',
        'Export to Airflow, Prefect, Kubeflow, GitHub Actions or GitLab CI',
      ],
      es: [
        'Pasos que se ejecutan en orden o en paralelo, con condiciones, abanico sobre una lista, reintentos, tiempos límite y caché',
        'Pasos integrados de carga de datos, validación, entrenamiento, evaluación frente al modelo en producción, registro, aprobación, despliegue, predicción por lotes y notificaciones',
        'Disparadores: a mano, por programación, cuando llegan datos nuevos, ante una alerta de deriva, desde un webhook o con un push de git',
        'Versiones inmutables de pipelines, historial de ejecuciones con registros y reejecución desde un paso fallido',
        'Define pipelines en el editor visual, en YAML o en Python, y ejecútalos desde la línea de comandos o CI',
        'Exporta a Airflow, Prefect, Kubeflow, GitHub Actions o GitLab CI',
      ],
    },
    docs: [
      { slug: 'guides/pipelines/orchestration', label: { en: 'DAG pipelines and orchestration', es: 'Pipelines DAG y orquestación' } },
      { slug: 'guides/pipelines/pipeline-studio', label: { en: 'Pipeline Studio', es: 'Pipeline Studio' } },
    ],
  },
  {
    id: 'genai',
    icon: 'genai',
    title: { en: 'GenAI operations', es: 'Operaciones de IA generativa' },
    summary: {
      en: 'Version your prompts, trace LLM applications, evaluate them on real traffic and route calls through a gateway with budgets.',
      es: 'Versiona tus prompts, traza aplicaciones con LLM, evalúalas con tráfico real y enruta las llamadas por una pasarela con presupuestos.',
    },
    bullets: {
      en: [
        'A prompt registry: immutable versions, aliases, diffs, variables rendered on the server and a record of where each version is used',
        'A trace receiver over OpenTelemetry (OTLP over HTTP), reading the GenAI and OpenInference conventions',
        'Evaluation on traces with judges, and online rules that sample live traffic and alert',
        'An LLM gateway with fallback, budgets, rate limits, cost tracking and masking of personal data in traces',
        'Evaluation runs that compare prompts and models on your own examples',
      ],
      es: [
        'Un registro de prompts: versiones inmutables, alias, diferencias, variables renderizadas en el servidor y registro de dónde se usa cada versión',
        'Un receptor de trazas sobre OpenTelemetry (OTLP sobre HTTP), que lee las convenciones de GenAI y OpenInference',
        'Evaluación sobre trazas con jueces, y reglas en línea que muestrean el tráfico real y alertan',
        'Una pasarela de LLM con respaldo, presupuestos, límites de tasa, seguimiento de costos y enmascaramiento de datos personales en las trazas',
        'Ejecuciones de evaluación que comparan prompts y modelos sobre tus propios ejemplos',
      ],
    },
    docs: [
      { slug: 'api/prompts', label: { en: 'Prompts', es: 'Prompts' } },
      { slug: 'api/llm-tracing', label: { en: 'LLM tracing', es: 'Trazas de LLM' } },
      { slug: 'api/llm-evaluation', label: { en: 'LLM evaluation', es: 'Evaluación de LLM' } },
      { slug: 'api/llm-endpoints', label: { en: 'LLM endpoints', es: 'Endpoints de LLM' } },
    ],
  },
  {
    id: 'scale',
    icon: 'scale',
    title: { en: 'Scale and integrations', es: 'Escala e integraciones' },
    summary: {
      en: 'Work with data larger than memory, read from your lake and warehouse, and move assets in and out of the tools you already use.',
      es: 'Trabaja con datos más grandes que la memoria, lee desde tu lago y tu almacén, y mueve activos desde y hacia las herramientas que ya usas.',
    },
    bullets: {
      en: [
        'Large data kept as partitioned Parquet, profiled without loading it all, with filters and aggregations pushed down to the source',
        'Train on a sample, then refit on all rows; score a whole dataset in partitions that resume after a failure',
        'Optional Dask, Ray and Spark engines when you want to scale out',
        'Object storage (S3-compatible, Google Cloud Storage, Azure Blob) with CSV, Parquet, JSON, Excel and Delta files',
        'Databricks SQL warehouses and Unity Catalog, plus SQL databases, Snowflake and BigQuery (beta)',
        'Hugging Face: preview and import datasets and models, with a license check, and push your own privately',
        'Import runs from Weights & Biases and export to Weights & Biases or Comet',
        'Airflow and Prefect packages to trigger runs from your orchestrator',
      ],
      es: [
        'Datos grandes guardados como Parquet particionado, perfilados sin cargarlos por completo, con filtros y agregaciones empujados a la fuente',
        'Entrena con una muestra y vuelve a ajustar con todas las filas; puntúa un dataset completo en particiones que se reanudan tras un fallo',
        'Motores opcionales Dask, Ray y Spark cuando quieras escalar horizontalmente',
        'Almacenamiento de objetos (compatible con S3, Google Cloud Storage, Azure Blob) con archivos CSV, Parquet, JSON, Excel y Delta',
        'Almacenes SQL de Databricks y Unity Catalog, además de bases de datos SQL, Snowflake y BigQuery (beta)',
        'Hugging Face: previsualiza e importa datasets y modelos, con revisión de licencia, y sube los tuyos en privado',
        'Importa ejecuciones desde Weights & Biases y exporta a Weights & Biases o Comet',
        'Paquetes de Airflow y Prefect para lanzar ejecuciones desde tu orquestador',
      ],
    },
    docs: [
      { slug: 'guides/data/connections', label: { en: 'Connect a database', es: 'Conectar una base de datos' } },
      { slug: 'guides/runs/import-runs', label: { en: 'Import runs', es: 'Importar ejecuciones' } },
    ],
  },
  {
    id: 'security',
    icon: 'security',
    title: { en: 'Security and self-hosting', es: 'Seguridad y autoalojamiento' },
    summary: {
      en: 'Install it on your own servers, sign in with your identity provider, and give each person exactly the access they need.',
      es: 'Instálalo en tus propios servidores, inicia sesión con tu proveedor de identidad y da a cada persona justo el acceso que necesita.',
    },
    bullets: {
      en: [
        'Licensed install on your servers with Docker Compose or Kubernetes (Helm), and Terraform for AWS; your data stays with you',
        'Single sign-on with OpenID Connect and SAML 2.0, and SCIM 2.0 provisioning with group-to-role mapping',
        'Two-step sign-in with authenticator apps and security keys, enforceable per workspace or for the whole install',
        'Roles from viewer to owner, annotator and analyst roles, and custom roles built from a permission list',
        'API keys with scopes, an audit log, and an outbound-connection guard on every integration',
        'Several API replicas with a shared scheduler lock',
        'Cost showback per run, deployment and LLM usage from prices you set, with budgets that alert you or pause new runs, an idle-resource report and CSV export',
      ],
      es: [
        'Instalación con licencia en tus servidores con Docker Compose o Kubernetes (Helm), y Terraform para AWS; tus datos se quedan contigo',
        'Inicio de sesión único con OpenID Connect y SAML 2.0, y aprovisionamiento SCIM 2.0 con asignación de grupos a roles',
        'Inicio de sesión en dos pasos con apps de autenticación y llaves de seguridad, exigible por espacio de trabajo o para toda la instalación',
        'Roles desde lector hasta propietario, roles de etiquetador y analista, y roles personalizados creados desde una lista de permisos',
        'Claves de API con alcances, un registro de auditoría y una protección de conexiones salientes en cada integración',
        'Varias réplicas de la API con un bloqueo compartido del programador',
        'Reparto de costos por ejecución, despliegue y uso de LLM a partir de precios que tú fijas, con presupuestos que avisan o pausan las ejecuciones nuevas, un informe de recursos inactivos y exportación a CSV',
      ],
    },
    docs: [
      { slug: 'security/overview', label: { en: 'Security overview', es: 'Resumen de seguridad' } },
      { slug: 'concepts/roles-and-permissions', label: { en: 'Roles and permissions', es: 'Roles y permisos' } },
      { slug: 'self-hosting/install', label: { en: 'Install', es: 'Instalación' } },
      { slug: 'self-hosting/platform-admin', label: { en: 'Platform administration', es: 'Administración de la plataforma' } },
    ],
  },
];

export interface Audience {
  id: 'ds' | 'mle';
  title: L10n;
  lead: L10n;
  bullets: L10nList;
}

/** "For data scientists / For ML engineers": comparison-free, plain statements. */
export const AUDIENCES: readonly Audience[] = [
  {
    id: 'ds',
    title: { en: 'For data scientists', es: 'Para científicos de datos' },
    lead: {
      en: 'Spend your time on the question and the model, not on plumbing.',
      es: 'Dedica tu tiempo a la pregunta y al modelo, no a la fontanería.',
    },
    bullets: {
      en: [
        'Work in notebooks on the platform or in your own editor, and log everything to one place',
        'Search settings with AutoML or with optimization studies, and see why a candidate won',
        'Reuse features with point-in-time joins instead of rebuilding them for every project',
        'Check data quality and compare dataset versions before you train',
        'Explain a model, analyze its errors and check fairness before anyone asks',
        'Hand a validated, documented model to engineering with its evidence attached',
      ],
      es: [
        'Trabaja en notebooks de la plataforma o en tu propio editor, y registra todo en un solo lugar',
        'Busca ajustes con AutoML o con estudios de optimización, y ve por qué ganó un candidato',
        'Reutiliza variables con uniones en el tiempo correcto en lugar de reconstruirlas en cada proyecto',
        'Revisa la calidad de los datos y compara versiones de datasets antes de entrenar',
        'Explica un modelo, analiza sus errores y revisa la equidad antes de que alguien lo pida',
        'Entrega a ingeniería un modelo validado y documentado con su evidencia adjunta',
      ],
    },
  },
  {
    id: 'mle',
    title: { en: 'For ML engineers', es: 'Para ingenieros de ML' },
    lead: {
      en: 'Run models as services you can version, observe and roll back.',
      es: 'Opera los modelos como servicios que puedes versionar, observar y revertir.',
    },
    bullets: {
      en: [
        'Run training as jobs with your own code, environments and GPUs, with distributed training when you need it',
        'Define pipelines as a graph, in YAML or in Python, with triggers and a gate against the live model',
        'Deploy to versioned endpoints or dedicated runtimes, with canary and blue/green rollouts',
        'Set latency and error objectives, run load tests and get alerts on drift and quality',
        'Control access with SSO, SCIM, two-step sign-in and custom roles',
        'Install it on your own Kubernetes cluster, and connect your lake, warehouse and orchestrator',
      ],
      es: [
        'Ejecuta el entrenamiento como trabajos con tu propio código, entornos y GPU, con entrenamiento distribuido cuando lo necesites',
        'Define pipelines como un grafo, en YAML o en Python, con disparadores y una compuerta frente al modelo en producción',
        'Despliega en endpoints versionados o en entornos dedicados, con despliegues canario y azul/verde',
        'Fija objetivos de latencia y errores, ejecuta pruebas de carga y recibe alertas de deriva y calidad',
        'Controla el acceso con SSO, SCIM, inicio de sesión en dos pasos y roles personalizados',
        'Instálalo en tu propio clúster de Kubernetes y conecta tu lago, tu almacén y tu orquestador',
      ],
    },
  },
];

export function pick<T extends { en: unknown; es: unknown }>(v: T, locale: Locale): T['en'] {
  return v[locale] ?? v.en;
}
