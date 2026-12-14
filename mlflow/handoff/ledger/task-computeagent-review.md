# Security review: self-hosted compute agent (feat/studio-v2-computeagent @ 3d7b8df4)

Read-only review of `git diff main...HEAD`. Threat model: the agent machine is fully malicious; the SaaS is public with open sign-up on a small shared VPS.
All paths are under `services/api/pycaret_server/` unless noted. Line numbers are from the branch HEAD.

## Verdict: CHANGES

The core trust design holds. I found no way for an agent to make the server unpickle its bytes, to touch another agent's or workspace's job, or to escalate beyond its own workspace. The must-fix items are resource-exhaustion and accounting gaps. The quarantine is sound, but the accounting and the DoS surface around it are not.

---

## MUST-FIX

### M1. Agent uploads bypass storage accounting and are never purged (disk fill by any free account)
- `api/agent_protocol.py:173-213` stores up to 512 MB (model) + 256 MB (onnx) per job under `agent-quarantine/`.
  `check_storage_left` (`:185`) compares against `_stored_bytes`, which is `_artifact_bytes` = `SUM(Trial.size_bytes)` (`billing/plans.py:214-222`).
  Only the artifact referenced by a **succeeded** finish gets `Trial.size_bytes` (`agents/service.py:607-609, 626`).
- Exploit: claim a job, PUT 512 MB model + 256 MB onnx, then `finish` with `status:"failed"` (or succeed without `artifacts`). The bytes stay on disk, are counted nowhere, and `check_storage_left` never trips.
  Nothing deletes them: `storage/purge.py:84-99` lists Pipeline, RegisteredModelVersion, Trial.stored_path, Notebook, Batch and Artifact, but not `AgentArtifact.stored_path`. The same applies to `DELETE /trials/{id}`, run delete, workspace delete and agent revoke.
  Repeat per run, per free account (1 agent is allowed on the free plan, `config.py`): about 768 MB of permanent disk per trial.
- Concurrency makes it worse: `agent_upload` (`:216-248`) has no limit on concurrent PUTs per agent. Each one spools up to 512 MB into `/tmp` (`SpooledTemporaryFile`, `:239`) before `check_storage_left` runs, so N parallel PUTs mean N x 512 MB of temp disk.
- Fix:
  - Include `AgentArtifact.size_bytes` in `_artifact_bytes`/`_stored_bytes`.
  - Make the check at upload time count the artifacts of the not-yet-finished job.
  - Delete `AgentArtifact` files on failed finish, trial and run delete, revoke, and in `collect_workspace_uris` (purge).
  - Allow one in-flight upload per agent (a semaphore or a DB flag).
  - Make the 512/256 MB caps plan-aware (free plan much lower).
  - Reject a second `kind` upload once an artifact for it exists, or delete the old one first (already done) and count it.
- Note: `infra/docker/nginx.ui.conf:29` has `client_max_body_size 8m` for `/api/`, so real model uploads get 413 in prod today. When you add a location for `/api/v1/agent/jobs/*/artifacts/*`, give it its own limit (not the global one) and `proxy_request_buffering off`.

### M2. Event and heartbeat flood: unbounded DB growth, no log budget
- `agents/service.py:336-373`, `api/agent_protocol.py:68-69, 122-125`, `service.py:327-328`. Each POST /events takes up to 200 events (`agent_max_events_per_post`) x message 2000 chars + payload up to 16 KB. There is no cap per job or run and no byte budget. The per-agent limit is 600 req/min (`config.py`), so about 3 MB per request x 600 = about 2 GB/min of `events` rows per agent. Heartbeat `progress` adds one more event per call.
- The repo already has the right tool: `billing/account_limits.py:298 claim_log_bytes` ("so a free account cannot fill the database"). It is not called from the agent path.
- Side effect: `api/llm.py:532` ("we send everything here") feeds every event of the run into the LLM prompt. The agent can burn the workspace's LLM spend (or push the prompt over the limit) and inject text into the model.
- Fix: charge `claim_log_bytes` for events and progress, add a hard per-job event count/byte cap (for example 5k events or 5 MB), drop `payload` for agent events, and bound what `run_summary` sends.

### M3. ONNX check: unbounded concurrency inside a request thread, and a weak sandbox
- `agents/service.py:612, 675-688` runs `verify_onnx_file` synchronously inside `finish` (a sync endpoint, so a threadpool thread plus an open DB session) for up to `agent_onnx_check_timeout_seconds` = 60 s CPU and 2 GB address space (`onnx_check.py:88-122`). There is no global or per-workspace semaphore.
  Exploit: a handful of free accounts each finish several jobs with a graph that makes the ORT optimizer spin, so the 40-thread pool, DB connections, CPU and RAM of the shared VPS are all taken. This DoS hits every tenant.
- The child is not truly isolated: `-I`, a scrubbed env, cwd=tmp and rlimits, but same uid, full filesystem read (`/data/.secrets/*`, sqlite, keys) and a network. A native bug in protobuf/onnx/onnxruntime means full read of server secrets. The server never loads the ONNX; it only serves it back as a download. The "verified" label is worth little against this exposure.
- `preexec_fn` (`:94`) in a multithreaded server is documented as deadlock-prone. Put `setrlimit` inside the child script, or use `prlimit`.
- `RLIMIT_NPROC` is not set. `capture_output=True` buffers child stdout/stderr unbounded in the parent (`:102`).
- The copy is made in the shared `/tmp` (`service.py:696 mkstemp`), so the model "directory" is `/tmp`. The checker only looks at top-level `graph.initializer` (`onnx_check.py:54-56`) and top-level `graph.node` domains. Subgraph nodes (If/Loop/Scan), `model.functions`, `Constant` and sparse tensor external data are not inspected. ORT resolves external data relative to the model's directory, so a tensor with `location=<name of another file in /tmp>` can read sibling temp files, and `str(exc)` goes into the 280-char `detail` shown in the UI.
- Fix:
  - Add a global `BoundedSemaphore(1-2)` plus a per-workspace limit, and run verification out of band (the job finishes as `unverified`, a worker verifies).
  - Copy into a private `mkdtemp(mode 0700)`.
  - Walk subgraphs and functions recursively (or reject any `data_location==EXTERNAL` anywhere).
  - Sandbox it for real (bubblewrap/nsjail/unshare `--net`, or a separate container with no secrets mounted) and set `RLIMIT_NPROC` and stdout caps.
  - Or drop the server-side parse and serve the file as an opaque, unverified download.

---

## SHOULD-FIX

1. `agents/auth.py:74-97`: the per-IP failed-token limiter runs **before** the token is checked, so a valid agent behind the same NAT/egress IP as a scanner gets 429. A valid agent should bypass the failure counter (check the token first, only count/limit failures).
   - Prod has `TRUST_FORWARDED_FOR=true` with hops=2 (`docker-compose.prod.yml:110-111`), so this is per real IP. If the hops value is ever wrong, a single junk-token loop disables all agents.
   - It also does a DB write plus commit on every authenticated request (`:89-90`, `last_seen_at`). Throttle it to once per 15-30 s.
2. `api/agent_protocol.py:140-159`: `/data` reads the whole dataset into memory (`read_upload_bytes`) and allows unlimited re-downloads while the job runs and the URL is valid (900 s TTL). At 600 req/min against a 250 MB-1 GB dataset (plan max) this is a memory DoS. Stream with `open_upload`, add a per-job download count (for example 3), and write the audit row once.
3. `worker.py:319`: `_pkl.loads(blob)` in batch-predict has no `refuse_quarantine`. It is not reachable today (agent trials have no `stored_path`, and promote is blocked), but `agents/trust.py` claims "the loader functions refuse a quarantine location". Add the guard there and in `serving.py` siblings. The guarded loaders are listed in the table below.
4. `notifications.py:260`: `run.error[:300]`, which comes from an agent's `error` (`agents/service.py:566, 1820` in the orchestrator reconcile), is emailed from our domain to the run creator. A compromised agent gets phishing text sent under mlflow.es's sender reputation. For agent-origin failures send a coded message, not agent text. The same applies to webhooks and Slack payloads.
5. `agents/service.py:568-574`: an agent-chosen `error_code` (any string up to 64 chars) and `error_params` land in `params["_error"]` and are resolved by the UI's i18n lookup. Allow-list the code against the known `agent_*` codes, otherwise store `agent_failed`.
6. `agents/service.py:594-600`: `metrics` accepts non-numeric/nested values (`sanitize_metrics` passes them through, `preflight.py:428`) and `explain` has no schema. The UI renders through React (no `dangerouslySetInnerHTML` found in `apps/web/src`), so XSS risk is low, but malformed values can crash chart components for every viewer. Validate `explain` against the server's own explain schema (the same function the hosted worker uses) and coerce metrics to finite numbers.
7. `agents/service.py:436-450, 453-491` (`requeue_job`/`sweep`): unconditional ORM updates from a stale read. Two sweeps (the scheduler job plus the claim path's `maybe_sweep`, and several uvicorn workers) can double-requeue, and a sweep can resurrect a job the agent finished in the same second. Use `UPDATE ... WHERE id=:id AND status='running' AND heartbeat_at < :cutoff`. Plan `max_run_seconds` is not applied to agent jobs (hard cap 24 h).
8. `agents/signing.py:43`: `hmac.compare_digest` with a non-ASCII `sig` raises `TypeError` (500). Encode to bytes first. This is cosmetic, not exploitable.
9. `billing/plans.py` `check_agent_limit`: if an operator override of the plan limits omits `max_compute_agents`, the plan means unlimited (fail-open). Fall back to `agent_max_per_workspace`.
10. Audit: agent routes are excluded from the middleware (`audit.py:62-64`), and claim/upload/finish/requeue write their own rows, which is fine. But `agent.job.data`/`upload` rows are unbounded (max 600/min). Failed-token attempts and token creation/rotate/revoke are only in the generic middleware rows. Add explicit `compute_agent.created|rotated|revoked` and `agent.auth_failed` (rate-sampled) rows.
11. UI copy-paste command (`api/compute_agents.py:92-98`, shown in `apps/web/src/pages/ComputeAgents.tsx:101-108`): `-e MLFLOW_AGENT_TOKEN=mlfa_...` on the command line ends up in shell history, the process list (`ps`, `/proc/<pid>/cmdline`, briefly) and `docker inspect` (`Config.Env`, forever). Advise:
    - `--env-file` (chmod 600) with the token line, or
    - `export MLFLOW_AGENT_TOKEN` via `read -rs` then `-e MLFLOW_AGENT_TOKEN` (no value on the command line), or
    - a Docker/Compose secret mounted as a file and read through `MLFLOW_AGENT_TOKEN_FILE` (new).
    - Pin the image: `mlflow-es/api:latest` (`config.py` `agent_docker_image`) is mutable. Use a version tag or digest. The agent container should also run `--read-only --cap-drop ALL --security-opt no-new-privileges` and with memory/CPU limits. The Dockerfile already uses uid 10001.
12. `agents/client.py`: refuse `http://` `MLFLOW_AGENT_URL` unless the host is localhost (the token goes over the wire in clear). It is also worth documenting that workspace editors can send arbitrary training specs to the admin's machine (reverse trust).
13. Defence in depth on the dispatch side: `runs/dispatch.py:556, 782` reads `agent_id` from `snapshot["compute"]` without re-validating workspace/revocation. It is safe today because `try_claim` re-checks the workspace (`service.py:249-251`), but add the check where the Job is created.
14. `api/compute_agents.py:86-89`: `_base_url` falls back to `request.base_url` (Host-derived) when `public_base_url` is unset. Require `public_base_url` in prod, as is already done for email.

---

## What was verified and holds

**Token handling**
- `mlfa_` + 256-bit random (`secrets.token_urlsafe(32)`), sha256 only stored, unique indexed (`auth.py:34-37`, `models.py`). Lookup by hash, so there is no timing oracle that matters.
- Scope: one agent = one workspace (`own_job` checks `job.agent_id == agent.id` and run workspace == agent workspace, `service.py:94-102`).
- Revoke and rotate take effect on the next request (token read from DB each time; `revoke` also fails queued/running jobs, `compute_agents.py:205-213`). Create/rotate are `SESSION_ONLY` for API keys (`auth/scopes.py`) and blocked for demo accounts (`demo.py`).
- Token appears only in the Authorization header. Never in a URL, log, audit payload (audit skips the prefix and redacts `*token*`) or response other than create/rotate (shown once). `list` returns only the 11-char prefix (`mlfa_` + 6 chars, about 36 bits of 256).

**Job claiming**
- `try_claim` filters `Job.agent_id == agent.id`, `kind == trial`, with an atomic conditional UPDATE. Other agents' or workspaces' jobs are never returned. Every job route uses `own_job`, which answers a uniform 404 for foreign or missing ids (no enumeration oracle). Replay of `finish` is idempotent, and a finished job gives `already_finished`/409.
- `own_job`-gated routes cover heartbeat, events, finish, data and upload. Data and upload require the job `running` and `locked_by == agent:<id>`, so the URLs die with the job.

**Signed URLs**
- HMAC-SHA256 over `agent|job|resource|exp` with a key derived from `jwt_secret` and a domain label; `compare_digest`; bound to agent, job and resource (`data`, `artifact:model`, `artifact:onnx`); 900 s TTL; no path component from the client (the server picks the file from the job payload and re-runs `authorize_upload` for the agent's workspace). A bearer token is also required. No path traversal surface.

**Quarantine and loaders**
- Agent trials: `stored_path=None` (`service.py:622`), `origin="agent"`, files under `agent-quarantine/<ws>/<run>/` (`trust.py`, `agent_protocol.py:187`).
- Every `_trial_access(..., loads=True)` route returns 409: plots, impact, model report PDF, download, ONNX export support, export (all formats incl. kit), promote, tune, ensemble, predict, cv, cohorts. `promote_run` (deployments.py:290-297) guards the best trial. A trial without `stored_path` is also skipped by the run zip (`run_downloads.py:79`), llm-vs, share charts, retraining and git export.
- Complete list of unpickle/joblib sites and their guard:

| Site | Guard |
|---|---|
| `api/plots.py:175-176` (`_load_pipeline_artifact`; callers `plots.py:414,527`, `model_report/facts.py:316`, `sharing/charts.py:63`) | `refuse_quarantine` + route `loads=True` |
| `api/runs.py:775,913,1924,2046,2221`, `api/impact.py:85`, `llm_vs/classic.py:111` | via `_uri_to_local_path` -> `refuse_quarantine` |
| `exports/common.py:94-95` | `refuse_quarantine` |
| `runs/ensembles.py:582-583`, `runs/orchestrator.py:651-654` | `refuse_quarantine` |
| `serving.py:174-180` (deployments predict, public forms, what-if, decision, fairness, MCP/agent_tools, challengers all go through the registry) | `refuse_quarantine` |
| `worker.py:319` (batch / scheduled predictions) | **no guard** (see should-fix 3) |

- Agent trials cannot become a Pipeline/RegisteredModelVersion (no stored_path, promote blocked), so deployments, public forms, share links, deploy kits, scheduled predictions and challengers cannot reach them. Server-side workers never claim agent jobs (`dispatch.py:696-700` keeps them off Redis and the in-process pool; `queue="agent"`).
- `is_quarantined` is a substring check on `/agent-quarantine/` (case-sensitive; fine on Linux/S3; on a case-insensitive FS it would be bypassable, dev only). Its inputs are server-built URIs only.
- Backup/restore is a server data-dir operation and does not interpret trials.

**Uploads and results**
- JSON bodies are capped by content-length x4 (`agent_protocol.py:44-48`; chunked bodies are bounded only by nginx 8m), result sizes by `_bounded` (2 MB each), depth 8, 300 keys, 1000 list items, strings 5000. Streamed uploads are counted while reading (caps 512/256 MB). `kind` is allow-listed. Artifact ids in `finish` must belong to the same job (`_own_artifact`).
- `Trial.params` keys the server trusts (`stored_path`, `fitted_pipeline_id`, `origin`) are not agent-settable. `params["_agent"]` is overwritten by the server (`service.py:613`).
- ONNX IPC is a single JSON line from a `python -I` child, with a status whitelist and a 280-char detail. No pickle IPC. ONNX download is only for `verified` ONNX, with `nosniff` and `attachment`.
- No `dangerouslySetInnerHTML`/`innerHTML` in `apps/web/src`; `Markdown.tsx` builds elements and filters link schemes; CSV export escapes formula cells including headers (`run_downloads.py:63-67,98`).

**Heartbeat/requeue**
- The agent can only fail or succeed its own jobs (own-workspace metrics are its own claim). Requeue returns the job to the same agent only (`agent_id` is never reassigned), bounded by `max_attempts`. It cannot starve other tenants' queues (separate `agent` queue). It can hold its own concurrency slots for up to 24 h, which is self-harm only.

## Not reviewed / not run
No tests, no SSH, no live site. Prod nginx/Caddy config beyond the repo's `infra/docker` was not seen; the `/api/v1/agent/*` timeout and body settings need to be checked there. The web UI was only grepped for sinks, not walked through.
