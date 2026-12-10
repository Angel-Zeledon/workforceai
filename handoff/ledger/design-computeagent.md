# Design: compute agents (bring your own compute)

Branch `feat/studio-v2-computeagent`. Status: implemented in this branch.

## What

A workspace admin registers a machine (laptop, on-prem server, cloud GPU VM) as a
**compute agent**. They run one command (a Docker container from our own image,
`docker run -e MLFLOW_AGENT_TOKEN=... -e MLFLOW_AGENT_URL=... <image> agent`; inside the
image it is `pycaret-server agent`). The agent connects OUTBOUND over HTTPS, long-polls
for jobs of its workspace that were assigned to it, downloads the job and its data
through signed time-limited URLs, trains with the same engine code, uploads the result and
reports heartbeats/progress. The run then shows up like a hosted run (ranking, leaderboard,
charts built from metrics, explainability). The Train step lets the user pick the target:
"mlflow server" or one of the workspace's agents (status, CPU / GPU / RAM as reported).

## Data model (one migration, head `b3e7c1a9d5f2`)

* `compute_agents`: id, workspace_id (FK cascade), name, `token_hash` (sha256, unique),
  `token_prefix` (display), created_by, `token_rotated_at`, `last_seen_at`, `info` JSON
  (reported: version, os, cpu_count, ram_gb, gpus[], frameworks{}), `revoked_at`.
  Status is derived: `revoked` / `online` (seen within `agent_offline_after_seconds`) / `offline`.
* `agent_artifacts`: quarantine ledger of everything an agent uploaded (kind `model`|`onnx`,
  storage uri, sha256, size, `status` quarantined|verified|rejected|unverified, job/trial/agent).
* `jobs.agent_id` (FK set null) + `jobs.heartbeat_at`; agent jobs use `queue="agent"`.
* `trials.origin` (`server` default | `agent`) and `trials.agent_id`.

## API

Management (user session/JWT, same role patterns as neighbours; create / rotate are
session-only for API keys; demo accounts blocked):

* `GET    /workspaces/{ws}/compute-agents`  (any member)
* `POST   /workspaces/{ws}/compute-agents`  (admin) -> token shown ONCE + the docker command
* `POST   /workspaces/{ws}/compute-agents/{id}/rotate-token` (admin) -> new token once
* `DELETE /workspaces/{ws}/compute-agents/{id}` (admin) -> revoke; its jobs fail
* `GET    /trials/{id}/agent-artifacts` / download of verified ONNX (viewer)

Agent protocol (`Authorization: Bearer mlfa_...`, only these routes accept an agent token,
and an agent token is accepted nowhere else):

* `POST /agent/hello`        report hardware, get intervals and limits
* `POST /agent/claim`        long poll (<= 25 s) for the next job assigned to this agent
* `POST /agent/jobs/{id}/heartbeat`  progress + lease extension; answers `cancel: true`
* `POST /agent/jobs/{id}/events`     engine events -> run event log / websocket
* `GET  /agent/jobs/{id}/data?exp&sig`  dataset bytes (signed, bound to agent+job)
* `PUT  /agent/jobs/{id}/artifacts/{kind}?exp&sig`  stream upload, size cap, sha256
* `POST /agent/jobs/{id}/finish`  metrics/params/explain + artifact checksums, or an error

Signed URL = HMAC-SHA256 (key derived from the JWT secret with a purpose label) over
`agent_id|job_id|resource|exp`; TTL `agent_signed_url_ttl_seconds` (15 min). The bearer token
is required as well as the signature (defence in depth: a leaked URL alone is useless).

## Scheduling

`RunCreate.compute_agent_id` / `PipelineSpecExecuteRequest.compute_agent_id`. dispatch_run
validates the agent (same workspace, not revoked, online; else 409 `compute_agent_offline`),
stores it on the snapshot, and every trial Job gets `agent_id` and `queue="agent"`. Such jobs
are never put on Redis nor on the in-process executor. Hosted GPU plan checks are skipped
(it is the user's hardware).

## Failure handling

* heartbeat every 15 s; no beat for `agent_heartbeat_timeout_seconds` (90 s) -> job requeued
  (attempts < max_attempts) else trial + job failed (`agent_lost`); a periodic sweeper and
  every claim/heartbeat call run the same function.
* a queued job whose agent has been offline for `agent_queue_timeout_seconds` (1 h) fails
  (`agent_offline`) so runs never hang.
* revoke: the agent's active jobs fail (`agent_revoked`). Token rotation: the old token is
  dead at once. User cancel: job cancelled; the agent learns it on the next heartbeat.
* a late `finish` from a job that was requeued/reassigned is refused (409), never applied.

## Security model

1. Tokens: `mlfa_` + 256 bits; only sha256 stored; shown once; revocable; rotatable; scoped
   to exactly one workspace by the row. Failed-token attempts are rate limited per IP.
   Per-agent request rate limit. Audit rows (SYSTEM) for create / rotate / revoke / claim /
   finish / requeue / lost / rejected artifact; mgmt routes are also covered by the audit middleware.
2. Authorization: every job route re-checks `job.agent_id == agent.id` and the job's run
   belongs to the agent's workspace; unknown and foreign jobs answer the same 404. The data
   route serves only the dataset named on that job's run snapshot (resolved server side from
   the DB, workspace checked with `authorize_upload`), never a path from the request.
3. Limits: events <= 200 per post and 64 kB each; metrics/params JSON size caps; model
   upload <= `agent_max_artifact_bytes` (512 MB), ONNX <= 256 MB, enforced while streaming;
   storage plan check; plan limit `max_compute_agents` (free 1, pro 5, team 25, self-hosted 25).

### Artifact safety policy (decision)

A malicious agent can upload anything where a model should be. The server loads pickles in
at least a dozen in-process places (predict, plots, report, deploy, ensembles, ...), so the
only safe rule is: **the server never unpickles a byte that came from an agent, anywhere.**

* The pickle of an agent-trained model is stored in a quarantine key space
  (`agent-quarantine/<workspace>/<run>/...`) and recorded in `agent_artifacts`. The Trial's
  `stored_path` stays NULL (`origin="agent"`), so every existing loader sees "no artifact"
  and cannot reach it. Routes that would load a model (predict, plots, cv, cohorts, report,
  impact, tune, ensemble, promote, export, deploy) additionally answer a coded 409
  `agent_model_not_loadable` through one helper (`agents/trust.py`).
* What the server *does* accept from an agent is data: metrics, params, the explain JSON
  (schema checked, capped, NaN stripped), the event stream, and an optional ONNX export. ONNX
  is a graph, not code: it is parsed only in a short-lived child process (`python -I`, scrubbed
  environment, CPU/memory/file-size rlimits, wall clock timeout) which runs `onnx.checker`,
  rejects non-standard operator domains and loads an onnxruntime session. Result stored as
  `verified` / `rejected` / `unverified` (onnxruntime not installed). Only `verified` ONNX is
  downloadable from the trial.
* Predict/deploy of agent-trained models on the hosted server is not offered in this
  version; the model stays on the user's side (the agent keeps it) and the verified ONNX can
  be downloaded. Serving verified ONNX from the API (or from the user's own agent) is the next step.

## UI

Workspace settings > Compute (new section): add agent (name -> token + copyable command with
a HelpTip), list with status dot, last seen, CPU/GPU/RAM, active jobs, rotate, revoke (confirm).
Train step: a "Where to train" selector (mlflow server | each agent with status and hardware;
offline agents disabled). A GPU agent online shows a hint that GPU training is available.
Strings en + es, HelpTips, 375 px friendly.

## Not in this version / open questions

* Deep-learning model catalogue is still the server's; agents report frameworks and the UI
  shows the GPU hint, but listing agent-only algorithms needs a catalogue exchange.
* Follow-on actions (tune / blend / stack) on agent trials are refused: they would load the
  model on the server. They could be routed back to the same agent later.
* Server-side serving of verified ONNX.
