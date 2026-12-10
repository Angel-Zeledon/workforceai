# Cómputo gestionado: pools en tu clúster de Kubernetes

English: [managed-compute.md](managed-compute.md)

Un **pool de cómputo** es un grupo de nodos que mymlflow arranca en tu clúster de Kubernetes
cuando hay trabajo esperando y para cuando llevan un rato inactivos. Cada nodo es un
[agente de cómputo](README.es.md) que la plataforma lanza por ti, así que todo lo que corre
un agente lo corre un pool: trabajos de entrenamiento (también distribuidos con torchrun),
trials de AutoML y de ajuste, y modelos empaquetados. Los servidores de notebooks y los
runtimes de serving también pueden correr en un pool, como pods propios.

## 1. Conecta un clúster

**Ajustes del espacio de trabajo > Cómputo > Cómputo gestionado > Conectar un clúster.**

- **Kubeconfig**: pega un kubeconfig con un token bearer o un certificado de cliente. Se
  rechazan los plugins exec y auth-provider y las rutas a archivos (el servidor nunca
  ejecuta un programa ni lee un archivo que indique un usuario). El kubeconfig se
  comprueba, se guarda cifrado y no se vuelve a mostrar.
- **El acceso propio de este servidor**: solo si el operador puso
  `PYCARET_K8S_ALLOW_IN_CLUSTER=1` (la API corre en el clúster y su cuenta de servicio puede
  crear pods).

Dale a la cuenta un `Role` en un namespace (por defecto `mymlflow-compute`) con `create`,
`get`, `list` y `delete` sobre `jobs`, `pods`, `pods/log`, `services`, `secrets`,
`persistentvolumeclaims`, `networkpolicies`, `deployments` y `horizontalpodautoscalers`, y
`patch` sobre `deployments`, `services`, `secrets` y `horizontalpodautoscalers`.
**Comprobar** lee la versión del clúster y pregunta a Kubernetes (SelfSubjectAccessReview)
si tiene cada permiso. El chart de Helm incluye el Role en `compute-executor-rbac.yaml`
(apagado salvo `computeExecutor.enabled=true`).

## 2. Añade un pool

| Campo | Significado |
|---|---|
| Ejecuta | trabajos de entrenamiento, trials de AutoML y de ajuste, servidores de notebooks, runtimes de serving |
| CPU / memoria / GPU por nodo | lo que cada nodo pide a Kubernetes (requests = limits) |
| Tipo de GPU | se compara con lo que pide un trabajo (`A100`, `L4`, ...) |
| Nodos mínimos / máximos | mínimo `0` = **escalar a cero** |
| Parar nodos inactivos tras | minutos sin trabajo antes de parar un nodo |
| Nodos spot | añade el node selector y la toleration de la nube (GKE, EKS, AKS) o un taint genérico `mymlflow.io/spot` |
| Node selector, tolerations, priority class | ubicación, por la API (`PATCH .../compute/pools/{id}`) |

Los pods deben poder llegar al servidor: configura `PYCARET_PUBLIC_BASE_URL` o, para una
dirección interna del clúster como `http://mymlflow-api.mymlflow:8020`,
`PYCARET_K8S_AGENT_URL` (los nodos del pool aceptan `http` sin TLS solo para nombres
internos del clúster).

## 3. Envía trabajo a un pool

- **Trabajo de entrenamiento**: elige el pool en **Nuevo trabajo de entrenamiento >
  Recursos**, o envía `"compute": {"pool_id": "...", "spot": "prefer", "checkpoint": {"enabled": true}}`.
  Sin `pool_id`, `spot: "prefer"|"require"` deja que el servidor elija el pool más barato que encaje.
- **Run de AutoML**: `compute_pool_id` en el cuerpo del run (el pool debe ejecutar trials de AutoML).
- **Servidor de notebooks**: con `PYCARET_NOTEBOOK_SERVER_RUNTIME=kubernetes`, `pool_id` en
  el cuerpo de arranque (o el pool de notebooks más barato que encaje). La API debe llegar a
  `<pod>.<namespace>.svc.cluster.local`.
- **Runtime de serving**: `PUT /workspaces/{ws}/compute/serving/{runtime}` con
  `{"pool_id": ...}` crea su Deployment, Service y HPA en el namespace del pool. El Secret de
  entorno `mymlflow-serving-env` es del operador, igual que con Helm.

## Cómo se planifica

Cada 15 segundos (una réplica, la líder del planificador) el escalador:

1. revisa el pod de cada nodo. Un pod desalojado, expulsado o desaparecido marca el nodo
   como **desalojado**: su nodo de entrenamiento se reanuda en otro nodo sin gastar un
   reintento del trabajo (hasta `PYCARET_K8S_MAX_PREEMPTIONS`), y su trial de AutoML vuelve a la cola;
2. coloca el trabajo en espera por **prioridad del proyecto** (alta, normal, baja), luego
   **reparto justo** (el proyecto que menos usa de su cuota de CPU) y luego antigüedad. Un
   trabajo de varios nodos solo arranca cuando caben todos sus nodos. Los nodos inactivos se
   reutilizan antes de lanzar nuevos;
3. hace fallar el trabajo que esperó más que el tiempo máximo de cola del pool
   (`compute_pool_queue_timeout`);
4. para los nodos inactivos pasado el tiempo de inactividad, hasta el mínimo.

La vista **Nodos y cola** del pool dice por qué algo espera: un límite del proyecto (CPU,
memoria, GPU, trabajos), el pool está lleno, falta la dirección del servidor o no se puede
acceder al clúster.

## Nodos spot y checkpoints

El nodo recibe `SIGTERM` (el periodo de gracia del pool) antes de que la nube se lo lleve.
Con los checkpoints activados, el código del trabajo ve:

| Variable | Significado |
|---|---|
| `MLFLOW_CHECKPOINT_DIR` | escribe aquí los checkpoints (cualquier archivo) |
| `MLFLOW_RESUME=1`, `MLFLOW_RESUME_FROM` | un intento anterior dejó un checkpoint; ya está en la carpeta |
| `MLFLOW_ATTEMPT` | el número de intento |
| `MLFLOW_PREEMPTED=1` | un intento anterior fue desalojado |

El rango 0 sube la carpeta como un archivo cada pocos minutos si cambió, y una vez más
cuando el código termina. El archivo se guarda bajo el prefijo de cuarentena (el servidor
nunca lo abre) y se borra cuando el trabajo termina bien.

## Cuotas por proyecto

**Ajustes del espacio de trabajo > Cómputo > Cuotas y uso por proyecto** muestra, por
proyecto, lo que ocupan ahora sus nodos de pools, los trials que entrena en este servidor,
las horas de GPU del mes y el trabajo en espera. Un administrador fija:

- **Prioridad** (baja, normal, alta);
- **CPU, memoria, GPU y trabajos a la vez** en los pools: lo que los supera espera;
- **CPU y memoria por trial, trials a la vez**: también se aplican a los trials de AutoML y
  de ajuste que entrenan los workers de este servidor. Se limitan los hilos (BLAS, OpenMP,
  `n_jobs`) y un trial que supera su memoria se para con `trial_memory_limit`. Valores por
  defecto de la instalación: `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB` (se aplica el menor).

## Cuentas de evaluación

Las cuentas de evaluación tienen todas las funciones con: 1 clúster, 2 pools, 2 nodos de
pools en marcha a la vez y 1 GPU por nodo.

## Ajustes del servidor

| Variable | Por defecto | Significado |
|---|---|---|
| `PYCARET_K8S_ALLOW_IN_CLUSTER` | `0` | prestar la cuenta de servicio del servidor a los espacios de trabajo |
| `PYCARET_K8S_AGENT_IMAGE` | la imagen del agente | imagen de los nodos (un pool puede fijar la suya) |
| `PYCARET_K8S_AGENT_URL` | la URL pública | dirección con la que los nodos llegan a la API |
| `PYCARET_K8S_SCALER_INTERVAL_SECONDS` | `15` | intervalo del escalador |
| `PYCARET_K8S_NODE_START_TIMEOUT_SECONDS` | `900` | un nodo que nunca se conecta se marca como fallido |
| `PYCARET_K8S_MAX_PREEMPTIONS` | `10` | reanudaciones tras desalojo por trabajo |
| `PYCARET_K8S_CHECKPOINT_MAX_BYTES` | 2 GiB | tamaño máximo del archivo de checkpoint |
| `PYCARET_K8S_CHECKPOINT_INTERVAL_SECONDS` | `300` | intervalo de subida por defecto |
| `PYCARET_K8S_NOTEBOOK_STORAGE_GI` | `20` | volumen home de un servidor de notebooks en un pool |
| `PYCARET_TRIAL_CPU_LIMIT`, `PYCARET_TRIAL_MEMORY_GB` | ninguno | límites por trial en los workers de este servidor |
| `PYCARET_TRIAL_SLOT_WAIT_SECONDS` | `3600` | cuánto espera un trial un hueco del proyecto |
