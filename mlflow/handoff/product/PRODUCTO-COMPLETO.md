# mymlflow: descripción completa del producto (estado objetivo)

> Este documento describe el producto tal como quedará cuando termine todo el trabajo acordado (integración INT22, olas 1, 2 y 3 por perfil, PWA y responsive, herramientas científicas). Está pensado para dárselo a un LLM como contexto. Fecha: 2026-12-13.
>
> **Estado real a esa fecha:** la base (int21) ya pasa la campaña de pruebas casi completa. INT22 y las olas están integradas o en construcción, sin probar todavía. Producción (mlflow.es) corre una versión anterior (2026-12-07).

---

## 1. Qué es

**mymlflow** (dominio mlflow.es; app en app.mymlflow.com) es una **plataforma de datos, ML e IA autoalojada**. Cubre en un solo lugar lo que normalmente se reparte entre varias herramientas: ingeniería de datos, BI y análisis, ciencia de datos y AutoML, MLOps (registry, serving, monitoreo), GenAI y agentes, y herramientas para científicos.

- **Para quién:** cinco perfiles principales (ver sección 3), más científicos (químicos, físicos, estadísticos, matemáticos).
- **Promesa:** "todo lo que tienen las grandes plataformas, unido y fácil". La meta no es diferenciarse, sino tener todo lo que tienen los grandes (Databricks, Snowflake, Dataiku, DataRobot, SageMaker, Vertex AI, Azure ML, W&B, MLflow, herramientas tipo Airflow/dbt, BI tipo Metabase/Looker/Power BI, y herramientas de agentes tipo LangSmith/Langfuse), con la mejor integración entre las piezas.
- **Idiomas:** toda la interfaz, los errores y la documentación existen en inglés y español.
- **Ayuda en contexto:** junto a casi cada campo, configuración, métrica o concepto hay un icono "(?)". Al pasar el mouse, enfocar con teclado o tocar en el móvil, muestra una explicación corta (máximo 320 caracteres) en lenguaje simple.

## 2. Modelo de negocio y licencia

- **Venta de licencia** del software autoalojado. No hay planes por niveles ni funciones bloqueadas.
- **Cuentas de evaluación** (`PYCARET_EVALUATION_MODE`): todas las funciones habilitadas, con **topes de volumen claros** (por ejemplo, número de runs de AutoML por día, tamaño de modelos subidos, filas de pivots, reglas de seguridad por fila). La interfaz nunca dice "plan", "upgrade" ni "contacta a ventas". Una página de **Uso** muestra cada tope y cuánto se ha consumido.
- **Licencia limpia:** código propio (clean-room). No usa el paquete `mlflow` ni copia código, textos o interfaz de otros productos. Las dependencias son solo MIT, BSD, Apache-2.0, ISC o PSF; Terraform (MPL) se acepta únicamente como herramienta del operador. Es compatible con clientes que hablan el protocolo REST de MLflow, pero es un producto propio.

## 3. Perfiles y qué obtiene cada uno

La navegación se organiza por perfil. Cada usuario elige su perfil (al empezar o en su perfil) y obtiene una **página de inicio propia**: qué hacer después, elementos recientes, alertas y acciones rápidas. Los permisos no cambian por perfil; cambian el inicio y la navegación.

| Perfil | Qué hace en la app |
|---|---|
| **Ingeniero de datos (DE)** | Conecta fuentes, sincroniza de forma incremental, escribe transformaciones SQL con dependencias, hace backfills, define contratos de datos con SLA de frescura, orquesta pipelines, mantiene el feature store y el catálogo, y vigila calidad y linaje. |
| **Analista de datos (DA)** | Hace preguntas en lenguaje natural a sus datos, escribe SQL o usa el constructor visual, guarda consultas con parámetros, arma dashboards, explora con tablas dinámicas, cohortes y embudos, programa informes y alertas, usa métricas gobernadas y el modelo semántico, y comparte o embebe con seguridad por fila. |
| **Científico de datos (DS)** | Notebooks (JupyterLite y servidores por contenedor, con VS Code y SSH), AutoML y Autopilot, tuning de hiperparámetros, deep learning, tracking de experimentos, comparación de runs (Run Diff), explicabilidad, equidad, etiquetado, reproducibilidad, y estimación de costo y tiempo antes de lanzar. |
| **Ingeniero de ML (MLE)** | Registry con aprobaciones, compuertas de validación, despliegue (endpoints, canary, shadow, challengers, deploy a nubes externas), modelos subidos desde fuera (pickle, joblib, ONNX), monitoreo y drift, reentrenamiento, cómputo en agentes y Kubernetes, CI/CD, infraestructura (Helm, Terraform) y trazabilidad de cada predicción. |
| **Ingeniero de agentes (AE)** | Gateway de LLMs, prompts versionados, RAG (índices, conectores de documentos, guardrails), runtime de agentes con herramientas tipadas y aprobación humana, publicación de agentes con triggers y memoria, evaluaciones (offline y jueces online), traces y costos. |
| **Científicos** (químicos, físicos, estadísticos, matemáticos) | Banco de trabajo estadístico, matemática simbólica, solvers numéricos, unidades e incertidumbre, diseño de experimentos, moléculas, espectros, ajuste de curvas, importación de datos de instrumentos, informes con LaTeX y barridos de simulación (ver sección 11). |

**Traspasos entre perfiles**, que hacen que todo se sienta unido:
- El analista puede convertir una pregunta en un **pedido** al científico de datos.
- El científico entrena y el MLE despliega.
- Las **predicciones y la salud del modelo** quedan disponibles como **fuente de datos** para dashboards e informes.
- Una consulta guardada puede **materializarse como dataset versionado**.
- Un modelo desplegado se publica como **herramienta para agentes** (manifiesto JSON Schema).

## 4. Piezas transversales (lo que une el ecosistema)

- **Linaje completo:** fuente → versión de dataset → features → run → modelo → deployment → dashboard, informe o agente. También incluye notebooks, workflows, consultas, índices RAG y prompts. Hay un explorador visual del grafo, un panel lateral de linaje en cada detalle y análisis de impacto ("¿qué se rompe si cambio esto?").
- **Búsqueda global** en la paleta de comandos, sobre todos los tipos de entidad. Respeta permisos y proyectos privados.
- **Bandeja única:** notificaciones dentro de la app (campana), feed de actividad por workspace, proyecto y entidad, **una sola bandeja de aprobaciones** (promociones, compuertas, deploys y canary, consultas al LLM, acciones de agentes) y "seguir" cualquier entidad. También hay resumen por email.
- **Catálogo de datos:** tablas, versiones, dueños, tags, descripciones, columnas, certificación y búsqueda por columna.
- **Permisos coherentes:** una matriz central RBAC que clasifica cada ruta (lector, miembro, admin y roles personalizados). Workspaces y proyectos privados. Las llaves de API pueden atarse a un workspace. En modo demo se bloquean las escrituras.
- **Errores con código:** cada error tiene un código estable y un mensaje en inglés y español que dice cómo arreglarlo.
- **El LLM es solo asesor:** el LLM propone (configuración sugerida, razonamiento, riesgos) y el usuario aprueba. Nunca dispara acciones destructivas por su cuenta, tampoco a través de agentes.
- **Contrato único `RunConfig`:** el mismo JSON sirve desde el notebook, la API, la interfaz o un LLM.

## 5. Datos e ingeniería de datos

- **Conexión a cualquier fuente**, disponible para los perfiles DE, DS y DA desde una galería de conexiones por categoría. Cada fuente permite probar la conexión, explorar el esquema, previsualizar, importar como versión de dataset y sincronizar de forma incremental; también se usa desde el editor SQL, desde Pregúntale a tus datos, desde notebooks y desde pipelines.
  - **Archivos:** CSV/TSV, Excel (.xlsx/.xls/.xlsm), ODS, JSON/JSONL, Parquet, Avro, ORC, XML y comprimidos.
  - **SQL:** PostgreSQL, MySQL, MariaDB, SQL Server, Oracle, SQLite, DuckDB, ClickHouse, Trino/Presto y ODBC genérico.
  - **NoSQL:** MongoDB, Cassandra, Elasticsearch/OpenSearch, Redis, DynamoDB, Firestore y Cosmos DB.
  - **AWS:** RDS/Aurora, Redshift, Athena, DynamoDB y S3.
  - **Azure:** Azure SQL, Azure Database for PostgreSQL/MySQL, Synapse, Cosmos DB, Data Lake Gen2 y Blob.
  - **Google:** BigQuery, Cloud SQL, Spanner, Firestore, Bigtable y GCS.
  - **Warehouses y lakes:** Snowflake, Databricks y Delta Lake.
  - **Otros:** Hugging Face, Kafka, Google Sheets, APIs REST/JSON, y Excel con la fórmula `=PREDECIR()`.
  - Cada driver es opcional y de licencia permisiva. Las credenciales "ambientales" de la nube vienen apagadas por defecto.
- **Sincronización incremental** y refresco programado de conectores, con alertas si falla.
- **Transformaciones SQL:** modelos `select` con referencias entre sí, compilados a un DAG y materializados como tabla, vista o incremental con llaves. El cálculo se empuja a la fuente o a DuckDB. Cada modelo tiene pruebas, documentación e historial de ejecuciones. **Backfill** por partición o rango de fechas, con reintentos.
- **Contratos de datos** guardados por dataset (esquema, reglas, SLA de frescura), con chequeo programado y alertas.
- **Calidad de datos:** Data Doctor (diagnóstico), validación con reglas de expresión y agregadas, **cuarentena de filas**, e importación de suites de Great Expectations y pandera sin instalar esos paquetes.
- **Preparación sin código:** recetas que generan datasets derivados, y flujos visuales de limpieza y unión.
- **Escala:** tablas particionadas, estadísticas sin cargar todo en RAM y scoring por lotes en paralelo, con DuckDB, Dask, Ray o Spark.
- **Feature store:** definiciones, store offline y online (Redis), ingesta por streaming, transformaciones al momento de la petición, joins temporales en el warehouse (7 dialectos SQL) y drift de texto y embeddings.
- **Pipelines DAG** (tipo Workflows o Airflow): pasos de datos, entrenamiento, validación, notebook y agente; triggers, scheduler con un solo líder (lease en Redis y DB) y CI/CD.

## 6. Analítica y BI

- **Pregúntale a tus datos:** lenguaje natural → plan JSON ejecutado por código propio. El LLM no escribe código.
- **Editor SQL** de solo lectura con guardas (límite de filas, timeouts, parámetros siempre ligados), explorador de esquema, **constructor visual de consultas**, consultas guardadas con versiones, exportación a CSV.
- **Dashboards:** paneles de KPI, tabla, barras, líneas, torta y texto; filtros globales; versiones; enlace de solo lectura; **embebido firmado** con vencimiento y orígenes permitidos.
- **Explorar:** tablas dinámicas (agrupación por fecha, top-N con "otros", totales, porcentajes), comparación de segmentos, cohortes y embudos.
- **Modelo semántico:** entidades, relaciones (llaves y cardinalidad), medidas calculadas con inteligencia de tiempo (período contra período, acumulado del año, ventanas móviles) y jerarquías. Es una especificación JSON declarativa que se compila a SQL seguro y puede referenciar métricas gobernadas.
- **Métricas gobernadas:** con nombre, dueño, aprobación y análisis de factores clave.
- **Informes programados y alertas por umbral:** por email (HTML + CSV, bilingüe) o webhook firmado, con historial, "enviar ahora" y periodo de espera entre alertas.
- **Seguridad por fila:** reglas por usuario, grupo o rol aplicadas **dentro del ejecutor de consultas**, de modo que cubren SQL, pivots, dashboards, informes, preguntas y descargas. Si una regla no se puede aplicar, se niega el acceso. Incluye "ver como usuario" para admins.
- **Pronósticos y análisis con un clic** (series de tiempo, cohortes y embudos) reutilizando AutoML.

## 7. Ciencia de datos y entrenamiento

- **Motor AutoML** (basado en scikit-learn 1.7+, sin estado): clasificación, regresión, clustering, anomalías y series de tiempo. Hay **Autopilot** con muestreo estratificado (sin muestreo bajo 10 mil filas, mínimo 50 filas por clase), topes por workspace y top-N de modelos.
- **AutoDoc** (documentación automática del modelo en HTML, PDF y DOCX) y exportación del notebook de entrenamiento.
- **Tuning de hiperparámetros:** estudios con gráficos (Pareto, importancia), rangos editables, ejecución en agentes y `train_best`.
- **Deep learning:** redes neuronales, entrenamiento distribuido en agentes con GPU, fine-tune de visión (asistente de 4 pasos), visión por computador (clasificación; detección y segmentación con anotación de cajas y máscaras), **fine-tune de LLMs** y métricas propias.
- **Estimadores propios (BYO)** y métricas personalizadas.
- **Explicabilidad:** SHAP, reason codes (por qué el modelo decidió algo) y drivers.
- **IA responsable:** equidad, mitigación de sesgo y evidencia firmada para auditoría.
- **Etiquetado de datos:** proyectos de texto e imagen, roles, asignaciones y pre-etiquetado con LLM.
- **Tracking de experimentos:** runs, runs anidados, métricas (incluidos NaN e Infinity), parámetros, artefactos, tablas y media, dashboards de métricas y alertas. Autologging para scikit-learn, statsmodels, PyTorch y Spark ML. Es **compatible con clientes de MLflow**: puedes apuntar un cliente MLflow existente a mymlflow, e importar modelos en formato MLflow para servirlos.
- **Run Diff:** qué cambió entre dos runs (dataset, columnas, hiperparámetros, semilla) y cuánto movió la métrica.
- **Estimador de costo y tiempo** antes de lanzar un run.
- **Reproducibilidad:** reproducir un run exacto (código, entorno, digest de imagen, datos) y showback de costos.
- **Notebooks:** JupyterLite en el navegador, servidores por contenedor con VS Code y SSH, apagado por inactividad que respeta las sesiones SSH, y co-edición en vivo (opcional, apagada por defecto).
- **Desarrollo con código primero:** CLI `mymlflow`, archivo de proyecto (`mymlflow.yaml`/`MLproject`), entornos con imagen por digest y push a registry con retención.

## 8. MLOps: registry, despliegue y monitoreo

- **Registry:** versiones, aprobaciones, compuertas del validador en todas las vías de promoción, gobernanza (govern2) y rollback.
- **Subir modelos hechos afuera:** `.joblib`, `.pkl` y `.pickle` (scikit-learn y compatibles, incluidos los wrappers de XGBoost, LightGBM y CatBoost), boosters nativos (XGBoost `.json`/`.ubj`, LightGBM `.txt`, CatBoost `.cbm`), ONNX y modelos en formato MLflow.
  - Los pickles nunca se abren en el servidor: se validan y sirven en un **proceso aislado** (límites de memoria, CPU y archivos; sin secretos).
  - Si el modelo se puede convertir a ONNX con las mismas salidas, se sirve en ONNX.
  - Detecta el framework, la tarea, las columnas y las clases, y avisa si las versiones de las librerías no coinciden.
- **Serving:** endpoints versionados, runtimes bajo demanda, réplicas, canary (con aprobación), shadow y challengers. Los modelos ONNX corren en sandbox. Incluye **dry-run** (predecir sin registrar nada), contrato de entrada visible y **deploy a nubes externas** (deploytargets).
- **Integridad y trazabilidad:** cada artefacto lleva una firma HMAC y SHA-256 que se verifica antes de cargarlo. Cada predicción registra `trace_id`, la versión del modelo y la huella del input.
- **Batch:** predicciones programadas y scoring por lotes en particiones.
- **Monitoreo:** latencia, errores y volumen; drift por variable (incluidos texto y embeddings); ground truth y backtest; alertas; playbooks de drift con estado "degradado"; reentrenamiento inteligente (completo, incremental o mantener).
- **Despliegues externos:** monitoreo de modelos servidos en la plataforma del cliente.
- **Cómputo:** agentes de cómputo propios (CPU y GPU), Kubernetes con pools, escala a cero e instancias spot, y límites de recursos por job.

## 9. GenAI y agentes

- **Gateway de LLMs:** proveedores Claude y OpenAI, con presupuestos y topes por workspace.
- **Prompts** versionados, con playground y evaluación.
- **RAG:** índices, **conectores de documentos**, chunking, mejor recuperación, guardrails y conversaciones.
- **Evaluación de LLMs:** offline y con **jueces online** sobre traces en producción (reglas con presupuesto diario).
- **Traces** de LLMs y agentes, con costos.
- **Runtime de agentes:** registro de herramientas con JSON Schema (incluido el **manifiesto de herramientas por modelo desplegado**), ciclo de pasos con presupuestos y timeouts, **aprobación humana** para herramientas que escriben, y traces.
- **Publicar agentes:** triggers (programados, webhook, desde pipelines), memoria, evaluaciones de agente y versiones.
- **Servidor MCP:** herramientas de solo lectura sobre runs, modelos, deployments, notebooks, features, métricas y gobernanza, con scopes por herramienta.

## 10. Plataforma, seguridad y operación

- **Autenticación:** usuario y contraseña, Google/OIDC, **SAML SSO** (con AuthnRequest firmado y SLO), **SCIM** (aprovisionamiento automático), **2FA TOTP**, **passkeys** (WebAuthn) y dominios permitidos para SSO.
- **Autorización:** RBAC central, roles personalizados, workspaces y proyectos privados, y llaves de API con scopes.
- **Seguridad:** rate limiting, guardas SQL, sandbox para ONNX y pickles, firma de artefactos, control de egress, endurecimiento de imágenes y secretos externos opcionales.
- **Operación:** backup y restore, página de estado, healthchecks, scheduler con líder único, migraciones Alembic lineales, Docker Compose, **Helm** y **Terraform** (AWS, GCP, Azure).
- **Uso y topes:** una página de Uso con cada tope y su consumo.

## 11. Herramientas científicas (se agregan sin cambiar lo existente)

- **Estadística:** pruebas de hipótesis, regresión, GLM, modelos mixtos, análisis de potencia y análisis bayesiano.
- **Matemática simbólica (CAS)**, con resultados renderizados en LaTeX.
- **Solvers numéricos:** EDO, EDP y optimización.
- **Unidades y propagación de incertidumbre.**
- **Diseño de experimentos (DoE).**
- **Química:** moléculas en SMILES, descriptores y predicción de propiedades (RDKit, BSD).
- **Espectros y procesamiento de señales.**
- **Ajuste de curvas.**
- **Importación de datos de instrumentos de laboratorio.**
- **Informes reproducibles** con fórmulas en LaTeX.
- **Barridos de simulación** en agentes de cómputo o Kubernetes.

Todas las dependencias se revisan por licencia: SciPy, statsmodels, SymPy y RDKit son BSD; las LGPL, como ASE, quedan fuera.

## 12. Interfaz y acceso

- **Web app** (React + TypeScript), modo oscuro primero, formularios de una columna y sin funciones escondidas.
- **PWA instalable:** service worker que guarda en caché la interfaz pero nunca respuestas de la API con datos de usuarios, aviso de "nueva versión" y página sin conexión en inglés y español.
- **Móvil:** diseño propio para el móvil, que puede diferir bastante del de escritorio.
  - Navegación inferior con hoja "Más", tarjetas en lugar de tablas anchas, diálogos a pantalla completa y botones de al menos 44 px.
  - Monitoreo, alertas, aprobaciones, dashboards y estado de runs son de primera clase en móvil.
  - Los editores pesados (pipeline studio, SQL) se pueden usar, con aviso de que funcionan mejor en escritorio.
- **UX:** pantallas vacías que dicen qué hacer, opciones avanzadas ocultas hasta pedirlas, guía de primer uso por perfil y errores que explican cómo arreglarlos.
- **Clientes:** SDK de Python (`mlflow_es`), CLI `mymlflow`, servidor MCP, API REST documentada (OpenAPI con cada tag descrito) y compatibilidad con clientes MLflow.
- **Sitio y documentación:** mlflow.es con 13 grupos de capacidades y la página `/features`, y documentación en inglés y español. **learn** ofrece cursos de entrenamiento, entre ellos `dsmle` (9 módulos, 26 pasos).

## 13. Arquitectura (resumen técnico)

- **Monorepo:**
  - `packages/engine` (motor AutoML, sin estado);
  - `services/api` (FastAPI + SQLAlchemy + Alembic, PostgreSQL, Redis);
  - `apps/web` (Vite + React 18 + TypeScript);
  - `apps/site` y `apps/learn` (Next.js estático);
  - `packages/sdk-python`;
  - `packages/mcp-server`;
  - `infra/` (Docker, Helm, Terraform).
- **Trabajo pesado:** se empuja a la fuente (SQL, DuckDB) o a workers, agentes de cómputo o Kubernetes. Nunca corre sin límite en el proceso de la API, porque el servidor de referencia es un VPS de 4 núcleos.
- **Pruebas:** todo corre en contenedores Docker. Hay campañas completas (API en bloques, motor, SDK, MCP, web, sitio, learn y migraciones desde la versión de producción) y smoke tests de las imágenes.
