# Notebooks: servers, jobs and your own IDE

Español: [README.es.md](README.es.md)

Two kinds of notebook live side by side:

- **Browser notebooks** (JupyterLite): run in your browser tab, nothing to set up. Good for
  small data and quick looks. See [JupyterLite limits](#jupyterlite-limits).
- **Notebook servers**: a real JupyterLab (or VS Code in the browser) with the full `pycaret`
  engine and the `mlflow_es` SDK, running on **your workspace's compute agents**.

## Notebook servers

One server per person and workspace. **Start** it from the Notebooks page, pick a size and
**Open**. Your files live in a private **home volume** that survives stops and restarts: stop a
server and start it again and everything is where you left it.

| Concept | Meaning |
|---|---|
| Size | CPU / memory / GPU preset. Sizes the chosen machine cannot offer are shown disabled with the reason. |
| Idle shutdown | A server with no kernel activity stops by itself (default 60 min; you can set 5 min to 24 h). The page shows the countdown. Output of a running cell counts as activity. |
| Access | `full` (can write and track) or `read_only` (the kernel's key can only read and log metrics). |
| Flavor | `jupyterlab` or `code-server` (VS Code in the browser, only when the image was built with it). |

### Security model

- Servers run on **your compute agents, never on the API host**. The agent only makes outbound
  connections: nothing on your machine is exposed to the internet.
- The browser reaches a server through the API **proxy**, on a **separate origin**
  (`PYCARET_NOTEBOOK_SERVER_ORIGIN`), because notebook output is untrusted JavaScript and must
  never share an origin with the app. Opening a server exchanges a 60-second signed ticket for a
  path-scoped, HttpOnly cookie.
- Inside the server the SDK uses a **short-lived key bound to that workspace** (8 h, renewed
  while the server runs). It is written to `~/.config/mymlflow/credentials.json`, not into the
  environment, and stops working when the server stops.
- Containers run as a non-root user with all capabilities dropped and `no-new-privileges`; the
  port is published on the agent's loopback only. Start and stop are written to the audit log.

### Run it on an agent

Start the agent with notebook support (image `mymlflow/notebook-server`, built with
`infra/docker/Dockerfile.notebook-server`):

```yaml
# docker-compose example for the machine that runs the agent
services:
  agent:
    image: <the mymlflow image> agent
    environment:
      MLFLOW_AGENT_URL: https://app.example.com
      MLFLOW_AGENT_TOKEN: mlfa_...
      MLFLOW_AGENT_NOTEBOOKS: "1"
      MLFLOW_AGENT_NOTEBOOK_IMAGE: mymlflow/notebook-server:latest
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock   # the agent starts the notebook containers
```

On the API side (all `PYCARET_`-prefixed):

| Variable | Meaning |
|---|---|
| `PYCARET_NOTEBOOK_SERVERS_ENABLED` | `true` turns the feature on (default off). |
| `PYCARET_NOTEBOOK_SERVER_RUNTIME` | `agent` (default): servers run on compute agents. |
| `PYCARET_NOTEBOOK_SERVER_IMAGE` | Image agents start (default `mymlflow/notebook-server:latest`). |
| `PYCARET_NOTEBOOK_SERVER_ORIGIN` | Origin that serves the proxy only, e.g. `https://nb.example.com`. |

Route that origin to the API with only `/api/v1/notebook-servers/*/(enter|proxy/*)` allowed
(WebSockets included); `infra/docker/Caddyfile.mymlflow.example` has a ready block.

### Several API replicas (Kubernetes / Helm)

The agent holds one WebSocket tunnel per server, and that socket ends on a single API replica. With
`PYCARET_NOTEBOOK_TUNNEL_BROKER=auto` (default) the API uses a Redis broker whenever
`PYCARET_RUNS_BACKEND=redis`, which is the Helm default: the replica that holds the tunnel publishes an
owner key (`nbt:owner:<server id>`, refreshed every TTL/3) and every other replica relays browser
requests and WebSockets to it over Redis pub/sub. **Sticky sessions are not required.** With one replica
(`memory`) nothing changes and Redis is not used for notebooks.

| Variable | Meaning |
|---|---|
| `PYCARET_NOTEBOOK_TUNNEL_BROKER` | `auto` (default), `memory` (in-process only) or `redis` (force it; uses `PYCARET_REDIS_URL`). |
| `PYCARET_NOTEBOOK_TUNNEL_OWNER_TTL_SECONDS` | Lifetime of the owner key (default 30). If a replica dies, requests fail until the agent reconnects (a few seconds) or the key expires. |

In Helm set these under `api.env` (see the commented lines in `values.yaml`); the notebook origin
(`PYCARET_NOTEBOOK_SERVER_ORIGIN`) needs its own Ingress host that forwards only
`/api/v1/notebook-servers/*/(enter|proxy/*)`, WebSockets enabled, with a generous read timeout. Install
the Redis extra (`pycaret-server[redis]`, included in `[prod]`).

### Stopping idle servers from other features

`pycaret_server.notebooks.servers.stop_idle_notebooks(db, older_than, workspace_id=None)` stops running
servers idle for longer than `older_than` (a `timedelta`; never longer than each server's own idle
timeout allows), audited as `notebook.server.idle_stop`, and returns the stopped ids. The cost controls
call it from their scheduler; the regular reaper keeps applying each server's own timeout.

## Notebook jobs and schedules

Tag one cell `parameters` (View > Cell toolbar > Tags) with the defaults:

```python
alpha = 0.1
target = "churn"
```

A **run** executes the notebook headless on a compute agent with your values injected right
after that cell (papermill style), stores the executed notebook and records the duration and the
number of cells that failed.

```bash
mymlflow runs submit NOTEBOOK_ID -p alpha=0.5 -p target=churn --wait -o out.ipynb
```

```python
client.notebooks.submit_run(nb_id, parameters={"alpha": 0.5}, wait=True)
client.notebooks.schedule(workspace_id, nb_id, cron="0 6 * * *", parameters={"alpha": 0.5})
```

A schedule is a regular schedule of kind `notebook_run` (UTC cron or fixed interval).

## Versions and git sync

Every save records a version (the last 50 are kept on evaluation accounts; licensed installs
keep all). List them, compare two (a cell-level diff), or **restore** one: restoring adds a new
version, nothing is lost. `git push` writes the notebook (outputs stripped by default) to the
workspace's connected repository; `git pull` imports the repository copy as a new version.

## Notebooks in pipelines

`GET /notebooks/{id}/pipeline-step` (`client.notebooks.pipeline_step(id)`) describes a notebook
as a pipeline step: `kind: "notebook"`, the pinned version, its `parameters` (from the tagged
cell), declared inputs and outputs, and the resources it needs. A pipeline passes parameters in;
the run executes it on an agent like any other job.

## JupyterLite limits

Browser notebooks run Python in WebAssembly (Pyodide): no `pycaret` engine, no GPU, a single
thread, memory limited by the tab, and no access to the network except what the page allows.
For data and tracking there is `mlflow_es_lite` (no dependencies):

```python
import mlflow_es_lite as mlf
c = mlf.connect(api_key=key, base_url="https://app.example.com", workspace_id=ws)
df = await c.datasets.to_dataframe(dataset_id)
await c.tracking.log_metric(run_id, "auc", 0.93)
```

The browser may call the API only if the operator set `NOTEBOOK_API_ORIGIN` on the notebooks
origin (it is added to the page's `connect-src`) and allowed the notebooks origin in the API CORS
list. Otherwise you get a `BlockedByBrowserError` that says exactly this. Use a notebook server
for anything heavy.

## Your own IDE

```bash
pip install mlflow-es
mymlflow login --url https://app.example.com   # approve the code in your browser
mymlflow whoami
```

`login` stores a 30-day key in `~/.config/mymlflow/credentials.json` (owner-only); the SDK reads
it, so `Client()` works in any script. `mymlflow logout` removes it.

- **VS Code**: in the browser (`code-server` flavor) or on your computer over SSH, see below.
  `mymlflow ide vscode` prints a settings snippet; `mymlflow ide devcontainer`
  writes `.devcontainer/devcontainer.json` and `.env.example` for Dev Containers / Remote.
- **JetBrains Gateway / PyCharm**: use the same dev container, or connect to the notebook
  server's address from the IDE's Jupyter integration. The server is behind the platform proxy,
  so use the URL that **Open** gives (it carries a one-minute ticket).
- Servers: `mymlflow servers list|start|stop|open`.

### VS Code in the browser

Start a server with the **code-server** editor (Notebook servers page, or
`mymlflow servers start --flavor code-server`). **Open in VS Code (browser)** (or
`mymlflow code SERVER_ID`) opens it in a new tab through the same one-minute ticket and proxy as
JupyterLab. code-server is MIT licensed and only present when the image was built with
`--build-arg INSTALL_CODE_SERVER=1`; otherwise the server stops with a clear message.

### VS Code on your computer and SSH

Start the server with at least one **SSH public key** (up to 5; the box on the page, or
`mymlflow servers start --ssh [--ssh-key ~/.ssh/id_ed25519.pub]`; without `--ssh-key` the CLI
reads your default public key). Then:

```bash
mymlflow ssh SERVER_ID                 # an interactive shell in the server
mymlflow ssh-config SERVER_ID >> ~/.ssh/config   # adds Host mymlflow-<id8> for any SSH client
```

With that host in your SSH config, VS Code's **Remote-SSH: Connect to Host...** lists
`mymlflow-<id8>`; JetBrains Gateway and `scp`/`rsync` work the same way. The **Connect your
editor** panel of the page shows the exact command and config block.

How it stays safe:

- Only the **public keys you listed** can log in: no passwords, no root, public-key
  authentication only. The key is checked by the server's own `sshd`, not by the platform.
- No port is open anywhere. The platform relays the bytes through the same **outbound tunnel**
  the compute agent already keeps open; `sshd` listens only on the agent host's loopback.
- Opening the relay needs an authenticated call that returns a **one-minute, single-purpose
  ticket** (`POST /notebook-servers/{id}/ssh-ticket`); only the server's owner gets one. Tickets
  of other purposes (the browser cookie) do not work and vice versa. `mymlflow ssh-proxy` is the
  `ProxyCommand` that does this for you.
- An open session counts as activity (the idle shutdown does not stop it), but only up to a cap:
  never longer than `PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS` (default 12; `0` = SSH never keeps a
  server alive) past the server's idle timeout, counted from when sessions first opened without a
  break. After that the server is stopped as idle like any other, and cost controls that stop idle
  servers follow the same rule. At most 4 sessions per server; every connection is written to the
  audit log (`notebook.server.ssh`).
- Servers that run directly on the API host in development cannot offer SSH
  (`notebook_ssh_unavailable`); a server started without keys must be started again with one
  (`notebook_ssh_not_enabled`).

Operations: build the image with `--build-arg INSTALL_SSHD=1` (OpenSSH server, BSD licence). The
entrypoint starts `sshd` as a normal user on port 2222 only when `MLFLOW_SSH_AUTHORIZED_KEYS_B64`
is set, with its host key stored in the user's home volume (so the fingerprint stays stable).

## Evaluation accounts

Evaluation accounts have every feature and these limits; licensed installs have none.

| Limit | Evaluation |
|---|---|
| Notebook servers at once | 1 |
| Server hours per month | 40 |
| Notebook job runs per month | 30 |
| Largest server | 2 CPU / 4 GB |
| Versions kept per notebook | 50 |
