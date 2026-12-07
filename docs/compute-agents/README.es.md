# Agentes de cómputo: entrena en tu propia máquina

English: [README.md](README.md)

El servicio alojado no tiene GPU. Un espacio de trabajo puede conectar su propia máquina
(un portátil, un servidor propio, una VM con GPU en la nube) como **agente de cómputo**. El
agente entrena con el mismo motor que el servidor, así que la ejecución aparece como
cualquier otra: ranking, tabla de resultados y gráficos.

## Cómo configurarlo

1. Abre **Ajustes del espacio > Cómputo**, escribe un nombre y pulsa **Añadir máquina**.
2. Copia las líneas que aparecen (solo se muestran una vez) y ejecútalas en la máquina.
   Solo necesita Docker. El token va a un archivo privado, no a la línea de comandos, así
   que no queda en el historial de tu terminal, en `ps` ni en `docker inspect`. Linux / macOS:

   ```bash
   umask 077
   cat > mlflow-agent.env <<'EOF'
   MLFLOW_AGENT_URL=https://tu-mlflow
   MLFLOW_AGENT_TOKEN=mlfa_...
   EOF
   docker run -d --name mlflow-agent --restart unless-stopped --no-healthcheck \
     --cap-drop ALL --security-opt no-new-privileges --env-file mlflow-agent.env \
     <la imagen de mymlflow, fijada a una versión> agent
   ```

   En Windows (PowerShell) se escribe el mismo archivo y se restringe a tu usuario con
   `icacls` (la pantalla muestra ambas versiones). La dirección debe ser `https://` (el agente
   rechaza `http://` salvo en localhost). Para una máquina con GPU añade `--gpus all`. El
   contenedor solo se conecta **hacia afuera** por HTTPS: no abras puertos ni cambies el
   cortafuegos. Las líneas que pegas
   sí quedan en el historial de tu terminal: bórralas de él (por ejemplo con `history -d`) o crea
   el archivo con un editor de texto. Borra el archivo cuando el contenedor esté en marcha, o
   déjalo legible solo para tu usuario. El contenedor es de solo lectura (`--read-only`, 2 GB de
   `/tmp`) y está limitado a 8 GB de memoria y 4 CPU: cambia `--memory` y `--cpus` según la máquina.
3. En el paso **Entrenar** elige **Dónde entrenar**: el servidor de mymlflow o la máquina
   (se muestran su estado, CPU, GPU y RAM; una máquina desconectada no se puede elegir).

Variables del contenedor: `MLFLOW_AGENT_URL`, `MLFLOW_AGENT_TOKEN`, y opcionales
`MLFLOW_AGENT_UPLOAD_MODEL=0` (el modelo entrenado se queda solo en la máquina) y
`MLFLOW_AGENT_MODEL_DIR` (guarda una copia de cada modelo en esa carpeta; monta un volumen).
El mismo programa corre sin Docker como `pycaret-server agent`.

En la misma pantalla: **Nuevo token** reemplaza el token (el anterior deja de funcionar al
instante; reinicia el contenedor con el nuevo) y **Eliminar** la revoca (sus entrenamientos
en curso o en espera fallan).

## Qué recibes y qué se queda en tu máquina

Métricas, ranking, tabla de resultados, gráficos construidos con ellos, explicaciones y el
registro del entrenamiento aparecen en mymlflow. **El modelo entrenado se queda en tu
máquina** (y, salvo que pongas `MLFLOW_AGENT_UPLOAD_MODEL=0`, una copia queda en una zona de
cuarentena de mymlflow que el servidor nunca abre). Predecir, los gráficos que necesitan el
modelo, informes, ajuste, mezcla y despliegue desde mymlflow no están disponibles para estos
modelos: responden `agent_model_not_loadable` (409). Si el modelo se puede convertir, el
agente envía también un archivo ONNX **solo cuando el servidor lo permite** (`PYCARET_AGENT_ONNX_VERIFY`: `off` es el valor por defecto en producción, donde una subida ONNX se rechaza con 409 `agent_onnx_not_available` y la API no analiza nada; `local` es el valor por defecto en autoalojado y desarrollo). La forma segura de activarlo en producción es un contenedor de aislamiento aparte, sin secretos ni red (trabajo futuro). Cuando se permite, mymlflow lo revisa en segundo plano (uno a la vez; como máximo 3 en espera por espacio y 20 en el servidor, los demás se guardan como `skipped`;
estado `pending` y luego `verified` / `rejected` / `unverified`, visible en el entrenamiento)
en un proceso aislado y, si es válido, puedes descargarlo desde el entrenamiento.

## Seguridad

* **Tokens**: uno por máquina, 256 bits aleatorios, solo se guarda su SHA-256, se muestra
  una vez, limitado a un espacio de trabajo, revocable y rotable. Un token incorrecto se ve
  igual que uno desconocido o revocado y tiene límite de intentos por IP; cada agente tiene
  también su límite. Un token de agente no abre nada salvo las rutas del agente, y una
  sesión de usuario o una clave de API no abre ninguna de ellas. Crear o cambiar la clave de
  una máquina exige una sesión de navegador (una clave de API no puede).
* **Autorización**: cada llamada de trabajo comprueba que el trabajo está asignado a esa
  máquina. Un trabajo de otra máquina, de otro espacio o inexistente responde 404.
* **Almacenamiento y avalanchas**: cada archivo subido cuenta como bytes guardados del
  espacio en cuanto llega, y la subida se rechaza a partir de su `Content-Length`, antes de
  leer un solo byte, si no cabe (el tamaño debe declararse; una subida a la vez por máquina;
  los bytes se preparan en la carpeta de artefactos, no en `/tmp`). Se borran los archivos de
  trabajos fallidos, reencolados, abandonados o revocados, de entrenamientos borrados y de
  espacios borrados. Las subidas tienen además un tiempo total máximo (15 min) y una velocidad mínima pasados los primeros 30 s, así que un goteo no ocupa el sitio; como máximo 4 subidas a la vez en el servidor y los bytes de las subidas en curso cuentan contra la cuota; cada agente puede tener 2 esperas largas abiertas (8 por espacio); un trabajo también se detiene en el tiempo máximo de ejecución del plan. Un trabajo puede escribir 5000 eventos / 5 MB, que cuentan en el
  presupuesto diario de registros; los latidos más rápidos que 2 s no se guardan; los eventos
  no guardan datos adjuntos y se recortan y limpian antes de cualquier prompt de IA. Los datos
  se envían en flujo y se pueden descargar 3 veces por trabajo.
* **Datos y subidas** usan URL firmadas ligadas a máquina, trabajo y recurso, válidas 15
  minutos, además del token. El servidor elige el conjunto de datos a partir del propio
  trabajo, solo del espacio de esa ejecución, y nunca revela su ruta de almacenamiento. Las
  subidas se reciben en flujo con tope de tamaño (512 MB modelo, 256 MB ONNX); resultados y
  eventos también tienen tope.
* **Vida**: latidos cada ~15 s. Tras 90 s de silencio un trabajo vuelve a la cola (hasta 3
  intentos) y después falla con `agent_lost`. Un trabajo en espera de una máquina
  desconectada una hora falla con `agent_offline`; uno que corre más de 24 h falla. Un
  resultado tardío de un trabajo reencolado o cancelado se rechaza (409).
* **Auditoría**: crear, rotar y eliminar una máquina pasan por el registro de auditoría con
  la persona que lo hizo; asignaciones, subidas, resultados, reencolados y pérdidas se
  registran como entradas `AGENT`.
* **Límites de plan**: `max_compute_agents` por espacio (gratis 1, pro 5, team 25;
  autoalojado `PYCARET_AGENT_MAX_PER_WORKSPACE`, 25 por defecto). Entrenar en tu máquina no
  usa el interruptor de GPU del plan alojado.

### Política de seguridad de artefactos

Una máquina maliciosa podría subir un pickle malicioso donde debería ir un modelo, y el
servidor deserializa modelos en muchos sitios. Por eso la regla es: **el servidor nunca
carga un solo byte que venga de un agente.** El pickle se guarda bajo `agent-quarantine/`,
anotado en `agent_artifacts`, y el `stored_path` del entrenamiento queda vacío para que
ningún cargador existente lo alcance. Las rutas que cargan modelos rechazan los
entrenamientos hechos en un agente y las propias funciones de carga rechazan una ubicación
de cuarentena. Del agente el servidor solo acepta datos (métricas, parámetros,
explicaciones, eventos) con topes de tamaño, y grafos ONNX, analizados en un proceso hijo
efímero `python -I`, en cola en segundo plano (nunca en un hilo de petición, uno a la vez por
defecto) con entorno limpio, su propio directorio privado vacío como directorio de trabajo,
límites de CPU, memoria y archivos puestos por el propio hijo, y un tiempo máximo. Rechaza
dominios de operadores no estándar, funciones y datos de tensores externos en cualquier parte
del modelo (subgrafos y constantes incluidos), y solo salen frases fijas. Lo que permite un
contenedor: el hijo corre bajo `unshare --net` (sin red) cuando el servidor lo permite; si no,
no hay bloqueo de red más allá del entorno limpio y de que el hijo no tiene código que abra
sockets. Corre con el usuario del propio servidor (sin chroot ni segundo uid en un contenedor
normal), así que un fallo nativo del analizador podría leer lo que ese usuario puede: el
veredicto es solo orientativo, el servidor nunca carga el archivo, y lo más seguro es montar
`/data/.secrets` en solo lectura o ejecutar la revisión en su propio contenedor.

## Ajustes (operadores)

Son los mismos que en la versión en inglés: `PYCARET_AGENT_MAX_PER_WORKSPACE` (25),
`PYCARET_AGENT_OFFLINE_AFTER_SECONDS` (60), `PYCARET_AGENT_HEARTBEAT_TIMEOUT_SECONDS` (90),
`PYCARET_AGENT_QUEUE_TIMEOUT_SECONDS` (3600), `PYCARET_AGENT_JOB_MAX_SECONDS` (86400),
`PYCARET_AGENT_SIGNED_URL_TTL_SECONDS` (900), `PYCARET_AGENT_MAX_ARTIFACT_BYTES` (512 MB),
`PYCARET_AGENT_MAX_ONNX_BYTES` (256 MB), `PYCARET_AGENT_RATE_LIMIT_PER_MINUTE` (600),
`PYCARET_AGENT_AUTH_FAIL_LIMIT` (20), `PYCARET_AGENT_DOCKER_IMAGE` (imagen que nombra el
comando de "añadir máquina"; por defecto la etiqueta de la versión del servidor, o un digest
para fijarla), `PYCARET_AGENT_MAX_EVENTS_PER_JOB` (5000), `PYCARET_AGENT_MAX_EVENT_BYTES_PER_JOB`
(5 MB), `PYCARET_AGENT_MAX_DATA_DOWNLOADS` (3), `PYCARET_AGENT_ONNX_CONCURRENCY` (1) y
`PYCARET_PUBLIC_BASE_URL` (obligatoria en producción: dirección que va en el comando), `PYCARET_AGENT_ONNX_VERIFY` (`off` en producción, `local` en el resto),
`PYCARET_AGENT_ONNX_PENDING_PER_WORKSPACE` (3) y `_QUEUE_MAX` (20), `PYCARET_AGENT_UPLOAD_MAX_SECONDS` (900), `_MIN_BYTES_PER_SECOND` (20000),
`_GRACE_SECONDS` (30), `PYCARET_AGENT_MAX_CONCURRENT_UPLOADS` (4), `PYCARET_AGENT_MAX_CLAIMS_PER_AGENT` (2) y `_PER_WORKSPACE` (8).

## Protocolo (referencia)

`Authorization: Bearer mlfa_...` en toda llamada bajo `/api/v1/agent`: `POST /hello`,
`POST /claim?wait=25` (espera larga, 204 si no hay nada), `POST /jobs/{id}/heartbeat`
(responde `cancel`), `POST /jobs/{id}/events`, `GET /jobs/{id}/data` (firmada),
`PUT /jobs/{id}/artifacts/{model|onnx}` (firmada), `POST /jobs/{id}/finish`.
Rutas de gestión: `GET|POST /workspaces/{id}/compute-agents`, `POST .../{agent}/rotate-token`,
`DELETE .../{agent}`.
