# Compute agents: train on your own machine

Español: [README.es.md](README.es.md)

The hosted service has no GPU. A workspace can connect its own machine (a laptop, an
on-prem server, a cloud GPU VM) as a **compute agent**. The agent trains with the same
engine as the server, so the run shows up like any other: ranking, leaderboard, charts.

## Set it up

1. Open **Workspace settings > Compute**, type a name and press **Add machine**.
2. Copy the line it shows (once) and run it on the machine. It needs Docker only:

   ```bash
   docker run -d --name mlflow-agent --restart unless-stopped --no-healthcheck \
     -e MLFLOW_AGENT_URL=https://your-mlflow -e MLFLOW_AGENT_TOKEN=mlfa_... \
     <the mlflow image> agent
   ```

   For a GPU machine add `--gpus all`. The container only connects **out** over HTTPS:
   open no port and change no firewall.
3. In the **Train** step choose **Where to train**: the mlflow server, or the machine
   (its status, CPU, GPU and RAM are shown; an offline machine cannot be chosen).

Environment of the container: `MLFLOW_AGENT_URL`, `MLFLOW_AGENT_TOKEN`, optional
`MLFLOW_AGENT_UPLOAD_MODEL=0` (keep the trained model on the machine only) and
`MLFLOW_AGENT_MODEL_DIR` (keep a copy of each model in that folder, mount a volume).
The same program runs without Docker as `pycaret-server agent`.

Manage a machine in the same screen: **New token** replaces its token (the old one stops
working at once; restart the container with the new one) and **Remove** revokes it
(its waiting and running trainings fail).

## What you get and what stays on your machine

Metrics, ranking, the leaderboard, charts built from them, explanations and the training
log appear in mlflow. **The trained model stays on your machine** (and, unless you set
`MLFLOW_AGENT_UPLOAD_MODEL=0`, a copy sits in a quarantine area of mlflow that the server
never opens). Predicting, plots that need the model, reports, tuning, blending and
deploying from mlflow are not available for these models: they answer
`agent_model_not_loadable` (409). If the model can be converted, the agent also sends an
ONNX file; mlflow checks it in an isolated process and, if it is valid, you can download it
from the trial.

## Security

* **Tokens**: one per machine, 256 random bits, only the SHA-256 is stored, shown once,
  scoped to one workspace, revocable, rotatable. Wrong tokens look the same as unknown or
  revoked ones and are rate limited per IP; each agent is rate limited too. An agent token
  opens nothing except the agent routes, and a user session or API key opens none of them.
  Creating or re-keying a machine needs a browser session (an API key cannot).
* **Authorization**: every job call re-checks that the job is assigned to that machine.
  A job of another machine, of another workspace or one that does not exist all answer 404.
* **Data and uploads** use signed URLs bound to machine, job and resource, valid 15 minutes,
  plus the bearer token. The server picks the dataset from the job itself, only from the
  run's own workspace, and never tells the agent its storage path. Uploads are streamed
  with a size cap (512 MB model, 256 MB ONNX), results and events have size caps.
* **Liveness**: heartbeats every ~15 s. After 90 s of silence a job goes back to the queue
  (up to 3 attempts), then fails with `agent_lost`. A job waiting for a machine that has
  been offline for an hour fails with `agent_offline`; a job running over 24 h fails.
  A late result from a job that was requeued or cancelled is refused (409).
* **Audit**: creating, rotating and removing a machine go through the audit log with the
  person who did it; claims, uploads, results, requeues and losses are logged as `AGENT`
  entries.
* **Plan limits**: `max_compute_agents` per workspace (free 1, pro 5, team 25; self-hosted
  `PYCARET_AGENT_MAX_PER_WORKSPACE`, default 25). Training on your machine does not use the
  hosted plan's GPU switch.

### The artifact safety policy

A malicious machine could upload a malicious pickle where a model should be, and the
server unpickles models in many places. The rule is therefore: **the server never loads a
byte that came from an agent.** The pickle is stored under `agent-quarantine/`, listed in
`agent_artifacts`, and the trial's `stored_path` stays empty so no existing loader can
reach it. Routes that load models refuse trials trained on an agent, and the loader
functions themselves refuse a quarantine location. The server accepts only data from an
agent (metrics, params, explanations, events) with size caps, and ONNX graphs, parsed in a
short-lived `python -I` child process with a scrubbed environment, CPU / memory / file
limits and a timeout, which rejects non-standard operator domains and external tensor data.

## Settings (operators)

| Variable | Default | Meaning |
|---|---|---|
| `PYCARET_AGENT_MAX_PER_WORKSPACE` | 25 | machines per workspace without a plan limit |
| `PYCARET_AGENT_OFFLINE_AFTER_SECONDS` | 60 | silence before a machine shows offline |
| `PYCARET_AGENT_HEARTBEAT_TIMEOUT_SECONDS` | 90 | silence before a running job is requeued / failed |
| `PYCARET_AGENT_QUEUE_TIMEOUT_SECONDS` | 3600 | offline time before waiting jobs fail |
| `PYCARET_AGENT_JOB_MAX_SECONDS` | 86400 | longest a job may run |
| `PYCARET_AGENT_SIGNED_URL_TTL_SECONDS` | 900 | life of data / upload URLs |
| `PYCARET_AGENT_MAX_ARTIFACT_BYTES` / `_MAX_ONNX_BYTES` | 512 MB / 256 MB | upload caps |
| `PYCARET_AGENT_RATE_LIMIT_PER_MINUTE` | 600 | requests per machine per minute |
| `PYCARET_AGENT_AUTH_FAIL_LIMIT` / `_WINDOW_SECONDS` | 20 / 300 | failed tokens per IP |
| `PYCARET_AGENT_DOCKER_IMAGE` | `mlflow-es/api:latest` | image named in the "add machine" command |

## Protocol (for reference)

`Authorization: Bearer mlfa_...` on every call under `/api/v1/agent`:
`POST /hello`, `POST /claim?wait=25` (long poll, 204 when idle), `POST /jobs/{id}/heartbeat`
(answers `cancel`), `POST /jobs/{id}/events`, `GET /jobs/{id}/data` (signed),
`PUT /jobs/{id}/artifacts/{model|onnx}` (signed), `POST /jobs/{id}/finish`.
Management routes: `GET|POST /workspaces/{id}/compute-agents`,
`POST .../{agent}/rotate-token`, `DELETE .../{agent}`.
