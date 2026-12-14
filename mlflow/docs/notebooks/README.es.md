# Cuadernos: servidores, trabajos y tu propio IDE

English: [README.md](README.md)

Hay dos tipos de cuaderno:

- **Cuadernos en el navegador** (JupyterLite): se ejecutan en la pestaña, sin instalar nada.
  Sirven para datos pequeños y vistazos rápidos. Mira [Límites de JupyterLite](#límites-de-jupyterlite).
- **Servidores de cuadernos**: un JupyterLab real (o VS Code en el navegador) con el motor
  `pycaret` completo y el SDK `mlflow_es`, que se ejecuta en **los agentes de cómputo de tu espacio**.

## Servidores de cuadernos

Un servidor por persona y espacio. **Inícialo** desde la página Cuadernos, elige un tamaño y
pulsa **Abrir**. Tus archivos viven en un **volumen personal** que sobrevive a paradas y
reinicios: detén el servidor, vuelve a iniciarlo y todo sigue donde lo dejaste.

| Concepto | Significado |
|---|---|
| Tamaño | Preajuste de CPU / memoria / GPU. Los tamaños que la máquina elegida no ofrece aparecen desactivados con el motivo. |
| Apagado por inactividad | Un servidor sin actividad de kernel se detiene solo (60 min por defecto; de 5 min a 24 h). La página muestra la cuenta atrás. La salida de una celda en curso cuenta como actividad. |
| Acceso | `full` (puede escribir y registrar) o `read_only` (la clave del kernel solo lee y registra métricas). |
| Variante | `jupyterlab` o `code-server` (VS Code en el navegador, solo si la imagen se construyó con él). |

### Modelo de seguridad

- Los servidores se ejecutan en **tus agentes de cómputo, nunca en el servidor de la API**. El
  agente solo hace conexiones salientes: nada de tu máquina queda expuesto a internet.
- El navegador llega al servidor por el **proxy** de la API, en un **origen distinto**
  (`PYCARET_NOTEBOOK_SERVER_ORIGIN`), porque la salida de un cuaderno es JavaScript no confiable y
  nunca debe compartir origen con la aplicación. Al abrir, un ticket firmado de 60 segundos se
  cambia por una cookie HttpOnly limitada a esa ruta.
- Dentro del servidor el SDK usa una **clave de corta duración ligada a ese espacio** (8 h, se
  renueva mientras el servidor funciona). Se escribe en `~/.config/mymlflow/credentials.json`, no
  en el entorno, y deja de valer al detener el servidor.
- Los contenedores corren sin root, sin capacidades y con `no-new-privileges`; el puerto solo se
  publica en el loopback del agente. Iniciar y detener quedan en el registro de auditoría.

### Ejecutarlo en un agente

Arranca el agente con soporte de cuadernos (imagen `mymlflow/notebook-server`, construida con
`infra/docker/Dockerfile.notebook-server`):

```yaml
# ejemplo de docker-compose para la máquina que ejecuta el agente
services:
  agent:
    image: <la imagen de mymlflow> agent
    environment:
      MLFLOW_AGENT_URL: https://app.example.com
      MLFLOW_AGENT_TOKEN: mlfa_...
      MLFLOW_AGENT_NOTEBOOKS: "1"
      MLFLOW_AGENT_NOTEBOOK_IMAGE: mymlflow/notebook-server:latest
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock   # el agente arranca los contenedores
```

En la API (todas con prefijo `PYCARET_`):

| Variable | Significado |
|---|---|
| `PYCARET_NOTEBOOK_SERVERS_ENABLED` | `true` activa la función (apagada por defecto). |
| `PYCARET_NOTEBOOK_SERVER_RUNTIME` | `agent` (por defecto): los servidores corren en agentes de cómputo. |
| `PYCARET_NOTEBOOK_SERVER_IMAGE` | Imagen que arrancan los agentes (por defecto `mymlflow/notebook-server:latest`). |
| `PYCARET_NOTEBOOK_SERVER_ORIGIN` | Origen que sirve solo el proxy, p. ej. `https://nb.example.com`. |

Dirige ese origen a la API permitiendo solo `/api/v1/notebook-servers/*/(enter|proxy/*)`
(con WebSockets); `infra/docker/Caddyfile.mymlflow.example` trae un bloque listo.

### Varias réplicas de la API (Kubernetes / Helm)

El agente mantiene un túnel WebSocket por servidor y ese socket termina en una sola réplica de la API.
Con `PYCARET_NOTEBOOK_TUNNEL_BROKER=auto` (por defecto) la API usa un broker Redis cuando
`PYCARET_RUNS_BACKEND=redis`, que es lo habitual en Helm: la réplica que tiene el túnel publica una clave
de propietario (`nbt:owner:<id del servidor>`, renovada cada TTL/3) y las demás réplicas le reenvían las
peticiones y WebSockets del navegador por pub/sub de Redis. **No hacen falta sesiones sticky.** Con una
sola réplica (`memory`) nada cambia y Redis no se usa para cuadernos.

| Variable | Significado |
|---|---|
| `PYCARET_NOTEBOOK_TUNNEL_BROKER` | `auto` (por defecto), `memory` (solo en proceso) o `redis` (forzarlo; usa `PYCARET_REDIS_URL`). |
| `PYCARET_NOTEBOOK_TUNNEL_OWNER_TTL_SECONDS` | Vida de la clave de propietario (30 por defecto). Si una réplica cae, las peticiones fallan hasta que el agente reconecta (unos segundos) o la clave expira. |

En Helm configúralas en `api.env` (líneas comentadas en `values.yaml`); el origen de cuadernos
(`PYCARET_NOTEBOOK_SERVER_ORIGIN`) necesita su propio host de Ingress que reenvíe solo
`/api/v1/notebook-servers/*/(enter|proxy/*)`, con WebSockets y un timeout de lectura amplio. Instala el
extra de Redis (`pycaret-server[redis]`, incluido en `[prod]`).

### Parar servidores inactivos desde otras funciones

`pycaret_server.notebooks.servers.stop_idle_notebooks(db, older_than, workspace_id=None)` para los
servidores en ejecución inactivos más de `older_than` (un `timedelta`; nunca más permisivo que el
timeout de cada servidor), registra `notebook.server.idle_stop` y devuelve los ids parados. Los controles
de costes lo llaman desde su planificador; el reaper normal sigue aplicando el timeout de cada servidor.

## Trabajos de cuaderno y programaciones

Etiqueta una celda como `parameters` (Ver > Barra de celda > Etiquetas) con los valores por defecto:

```python
alpha = 0.1
target = "churn"
```

Una **ejecución** corre el cuaderno sin interfaz en un agente de cómputo, con tus valores
inyectados justo después de esa celda (estilo papermill), guarda el cuaderno ejecutado y registra
la duración y cuántas celdas fallaron.

```bash
mymlflow runs submit NOTEBOOK_ID -p alpha=0.5 -p target=churn --wait -o salida.ipynb
```

```python
client.notebooks.submit_run(nb_id, parameters={"alpha": 0.5}, wait=True)
client.notebooks.schedule(workspace_id, nb_id, cron="0 6 * * *", parameters={"alpha": 0.5})
```

Una programación es una programación normal de tipo `notebook_run` (cron en UTC o intervalo fijo).

## Versiones y sincronización con git

Cada guardado crea una versión (las cuentas de evaluación conservan las últimas 50; las
instalaciones con licencia, todas). Puedes listarlas, comparar dos (diferencias por celda) o
**restaurar** una: restaurar añade una versión nueva y no se pierde nada. `git push` escribe el
cuaderno (sin salidas por defecto) en el repositorio conectado del espacio; `git pull` importa la
copia del repositorio como versión nueva.

## Cuadernos en pipelines

`GET /notebooks/{id}/pipeline-step` (`client.notebooks.pipeline_step(id)`) describe un cuaderno
como paso de pipeline: `kind: "notebook"`, la versión fijada, sus `parameters` (de la celda
etiquetada), entradas y salidas declaradas y los recursos que necesita. El pipeline pasa los
parámetros y la ejecución corre en un agente como cualquier otro trabajo.

## Límites de JupyterLite

Los cuadernos del navegador ejecutan Python en WebAssembly (Pyodide): sin el motor `pycaret`, sin
GPU, un solo hilo, memoria limitada por la pestaña y sin red salvo lo que la página permita. Para
datos y seguimiento existe `mlflow_es_lite` (sin dependencias):

```python
import mlflow_es_lite as mlf
c = mlf.connect(api_key=key, base_url="https://app.example.com", workspace_id=ws)
df = await c.datasets.to_dataframe(dataset_id)
await c.tracking.log_metric(run_id, "auc", 0.93)
```

El navegador solo puede llamar a la API si el operador definió `NOTEBOOK_API_ORIGIN` en el origen
de los cuadernos (se añade al `connect-src` de la página) y permitió ese origen en la lista CORS de
la API. Si no, recibes un `BlockedByBrowserError` que lo explica. Para trabajo pesado usa un
servidor de cuadernos.

## Tu propio IDE

```bash
pip install mlflow-es
mymlflow login --url https://app.example.com   # aprueba el código en el navegador
mymlflow whoami
```

`login` guarda una clave de 30 días en `~/.config/mymlflow/credentials.json` (solo tu usuario); el
SDK la lee, así que `Client()` funciona en cualquier script. `mymlflow logout` la borra.

- **VS Code**: en el navegador (variante `code-server`) o en tu ordenador por SSH, ver abajo.
  `mymlflow ide vscode` imprime un fragmento de ajustes; `mymlflow ide devcontainer`
  escribe `.devcontainer/devcontainer.json` y `.env.example` para Dev Containers / Remote.
- **JetBrains Gateway / PyCharm**: usa el mismo dev container, o conecta la integración Jupyter del
  IDE a la dirección del servidor. El servidor está detrás del proxy de la plataforma: usa la URL
  que da **Abrir** (lleva un ticket de un minuto).
- Servidores: `mymlflow servers list|start|stop|open`.

### VS Code en el navegador

Inicia un servidor con el editor **code-server** (página Servidores de cuadernos, o
`mymlflow servers start --flavor code-server`). **Abrir en VS Code (navegador)** (o
`mymlflow code SERVER_ID`) lo abre en una pestaña nueva con el mismo ticket de un minuto y el mismo
proxy que JupyterLab. code-server tiene licencia MIT y solo está si la imagen se construyó con
`--build-arg INSTALL_CODE_SERVER=1`; si no, el servidor se detiene con un mensaje claro.

### VS Code en tu ordenador y SSH

Inicia el servidor con al menos una **clave pública SSH** (hasta 5; el cuadro de la página, o
`mymlflow servers start --ssh [--ssh-key ~/.ssh/id_ed25519.pub]`; sin `--ssh-key` la CLI lee tu
clave pública por defecto). Después:

```bash
mymlflow ssh SERVER_ID                 # una terminal interactiva en el servidor
mymlflow ssh-config SERVER_ID >> ~/.ssh/config   # añade Host mymlflow-<id8> para cualquier cliente SSH
```

Con ese host en tu configuración SSH, **Remote-SSH: Connect to Host...** de VS Code lista
`mymlflow-<id8>`; JetBrains Gateway, `scp` y `rsync` funcionan igual. El panel **Conecta tu
editor** de la página muestra el comando y el bloque de configuración exactos.

Por qué es seguro:

- Solo entran las **claves públicas que indicaste**: sin contraseñas, sin root, solo autenticación
  por clave pública. La clave la comprueba el `sshd` del propio servidor, no la plataforma.
- No hay ningún puerto abierto. La plataforma reenvía los bytes por el mismo **túnel saliente** que
  el agente de cómputo ya mantiene abierto; `sshd` solo escucha en el loopback del equipo del agente.
- Abrir el relé exige una llamada autenticada que devuelve un **ticket de un minuto y de un solo
  uso** (`POST /notebook-servers/{id}/ssh-ticket`); solo lo obtiene el dueño del servidor. Los
  tickets de otros usos (la cookie del navegador) no valen aquí ni al revés. `mymlflow ssh-proxy`
  es el `ProxyCommand` que lo hace por ti.
- Una sesión abierta cuenta como actividad (el apagado por inactividad no la corta), pero solo hasta
  un límite: nunca más de `PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS` (12 por defecto; `0` = SSH nunca
  mantiene vivo un servidor) después del tiempo de inactividad del servidor, contado desde que las
  sesiones se abrieron sin interrupción. Pasado ese límite el servidor se detiene por inactividad
  como cualquier otro, y los controles de costes que detienen servidores inactivos siguen la misma
  regla. Máximo de 4 sesiones por servidor; cada conexión queda en el registro de auditoría
  (`notebook.server.ssh`).
- Los servidores que se ejecutan directamente en el equipo de la API en desarrollo no ofrecen SSH
  (`notebook_ssh_unavailable`); un servidor iniciado sin claves hay que iniciarlo de nuevo con una
  (`notebook_ssh_not_enabled`).

Operación: construye la imagen con `--build-arg INSTALL_SSHD=1` (servidor OpenSSH, licencia BSD). El
entrypoint arranca `sshd` como usuario normal en el puerto 2222 solo cuando existe
`MLFLOW_SSH_AUTHORIZED_KEYS_B64`, con su clave de host guardada en el volumen del usuario (la huella
se mantiene estable).

## Cuentas de evaluación

Las cuentas de evaluación tienen todas las funciones y estos límites; las instalaciones con
licencia no tienen ninguno.

| Límite | Evaluación |
|---|---|
| Servidores de cuadernos a la vez | 1 |
| Horas de servidor al mes | 40 |
| Ejecuciones de trabajos al mes | 30 |
| Servidor más grande | 2 CPU / 4 GB |
| Versiones por cuaderno | 50 |
