# Security review round 2: self-hosted compute agent (feat/studio-v2-computeagent)

Read-only review of `git diff main...HEAD` (worktree `.worktrees/sv2-computeagent`). No tests run, no SSH, no live site.
Paths are under `services/api/pycaret_server/` unless noted. Threat model: the agent machine is fully malicious; public SaaS, open sign-up, small shared VPS, single uvicorn process (no `--workers`, so per-process state in `_uploading` is effective).

## Verdict: CHANGES (2 must-fix, small; the rest should-fix)

All three first-round must-fixes are mostly closed. The new shared-code surface (upload gate, nginx location) is sound: the route matching is exact where it matters and an agent token opens nothing outside `/api/v1/agent/*`. What remains is a storage-leak gap that the first review asked to be closed (M1), and an unbounded ONNX queue that lets a free account pin a core indefinitely (M3 moved, not closed).

---

## MUST-FIX

### N1. ONNX check queue is unbounded and global: a free account can keep the shared CPU busy forever
- `agents/service.py:795-807` (`schedule_onnx_verification`): one `ThreadPoolExecutor(max_workers=agent_onnx_concurrency=1)` per process, unbounded work queue, no per-workspace or per-agent cap, no priority. `resume_onnx_checks` (`:810-815`, run by every sweep, 30 s) re-queues every `pending` row.
- Exploit: free account, one agent. Create runs through the API, claim each trial job, `finish` with a tiny (a few KB, so quota does not matter) ONNX that makes `onnx.checker`/ORT session creation spin to the 60 s CPU limit (`config.py:357`). Finish is allowed at up to 600 req/min, so the queue grows by far more than the 1 check/min the pool drains. One core of the VPS is pegged around the clock, every other tenant's ONNX check sits `pending` behind the attacker's backlog, and the in-memory queue and `pending` rows grow without bound. It is not one-per-agent: it is one global FIFO.
- Fix: cap pending ONNX artifacts per workspace (for example 3; further ones go straight to `unverified`), cap the global queue length, lower the child's priority (`os.nice(10)` in `_CHILD`), and shorten the timeout (10 s is plenty for a normal tabular graph). Optionally round-robin by workspace.

### N2. M1 is only partly closed: agent files and rows survive experiment/project delete, cancelled runs and late uploads; the "abandoned" sweep is dead code
- `agents/service.py:620-640` (`purge_abandoned_artifacts`) selects `AgentArtifact.trial_id.is_(None)`, but `api/agent_protocol.py:230-238` always sets `trial_id` from the job payload at upload time. The test (`tests/test_compute_agents_hardening.py:200-217`) forces `art.trial_id = None` by hand, so it passes while the real flow never matches.
- `purge_trial_artifacts` is called only from `api/trials.py:190`. `DELETE /projects/{id}` (`api/projects.py:167-190`) and `DELETE .../experiments/{id}` (`api/experiments.py:197-211`) cascade-delete runs and trials in the database and call `purge_trial_plot_caches`, but not the agent purge. `AgentArtifact.trial_id` has no FK, so rows and files stay.
  - Result: the bytes stay on disk and stay counted in `_artifact_bytes` (`billing/plans.py:222-241`, by `workspace_id`), and the user has no UI path to free them (the trial that listed them is gone). A user who deletes a project to free quota cannot get it back, and deleted data is retained on disk.
- Also left behind: a cancelled run (no purge on cancel), and an upload that finishes after the job ended. `_check_upload_target` checks the job is `running` only before the body is read; `_store_artifact` (`agent_protocol.py:205-250`) does not re-check, so an upload that completes after `finish`/requeue/cancel adds a row with `trial_id` set that nothing removes until the trial is deleted by hand.
- Fix: purge agent artifacts wherever trials are bulk deleted (project and experiment delete, same hook as `trial_ids_for`); make the abandoned sweep key on job state (job missing or over, and the artifact not referenced by a succeeded trial) instead of `trial_id IS NULL`; re-check `job.status == running and locked_by` inside `_store_artifact` under the same transaction; purge on cancel. Fix the test to use the real shape.

---

## First-round items: status

| Item | Status | Where / note |
|---|---|---|
| M1 uploads counted as stored bytes | FIXED | `billing/plans.py:222-241` sums `AgentArtifact.size_bytes` (including in-flight jobs), and excludes `Trial.origin == "agent"` so the same file is not counted twice. `origin` is NOT NULL with a server default (migration `20261130_0900_c5a9e2d7b1f3` line 86), so legacy rows are not dropped by `!=`. Deletion is derived (SUM of live rows): refunds cannot double count or go negative. |
| M1 refuse from Content-Length before body | FIXED | `agent_protocol.py:276-296` (411 without CL, cap, `_check_upload_target` before the first `request.stream()` chunk). Declared length is also enforced while streaming (`:303-309`). |
| M1 one upload per agent, staged in artifact dir | FIXED | `_uploading` set (`:253-255`) plus `agent-tmp` under `artifact_dir` (`:258-262`). Process-local, fine today because the API runs one process (see S2). |
| M1 purge on failed/requeued/revoked/trial delete/workspace delete | FIXED | `purge_job_artifacts` in `fail_job`, `requeue_job`, failed finish, finish (keep set); `purge_trial_artifacts` in trial delete; `storage/purge.py:98-103` for workspace delete. |
| M1 purge on experiment/project delete, abandoned, cancel | NOT FIXED | N2. |
| M1 plan-aware caps | PARTIAL | Caps are still 512/256 MB for every plan, but the declared length must fit the workspace's remaining storage (free 1 GB), so a free account is bounded at about 512 MB per upload. Acceptable. |
| M1 nginx location | FIXED | `infra/docker/nginx.ui.conf:42-60`, see section 2. |
| M2 event/heartbeat flood | FIXED | Per-job caps 5000 rows / 5 MB (`service.py:350-352`, settings `config.py:341-342`), payload dropped, text stripped to printable, bytes charged to the owner's daily log budget (`claim_log_bytes`), heartbeat stores at most every 2 s and a progress event every 10 s. `api/llm.py` prompt query limited to the last 200 events. Residual: the daily log budget is the workspace owner's prediction-log budget, so a compromised agent can use up the owner's monitoring logs for the day (inside its own workspace only). |
| M3 sync request-thread ONNX | FIXED, but see N1 | Now a background pool; trial finishes as `pending`. |
| M3 child isolation | PARTIAL (documented) | Verified against `agents/onnx_check.py`: `python -I`, scrubbed env, private mkdtemp 0700 inside `agent-tmp`, rlimits set by the child itself (no `preexec_fn`), no pipes, 4 KB result file, process-group kill on timeout, external data rejected in graph, subgraphs, sparse, attribute tensors, functions rejected, domains allow-listed. The code matches the docstring. Not isolated: same uid, full read of `/data/.secrets`, no network block unless `unshare --net` works (it normally does not inside an unprivileged container). A native bug in protobuf/onnx/ORT reading attacker bytes would expose the JWT and Fernet keys. This is an accepted, documented residual; it is the owner's call (see S1). |
| S1 token before failure limiter, last_seen throttle | FIXED | `agents/auth.py:93-124`; the gate does the same order (`upload_gate.py:143-171`). A valid agent is never counted or throttled. |
| S2 `/data` streaming + download cap | FIXED | `agent_protocol.py:140-185`, 3 downloads, one audit row. |
| S3 `worker.py` batch-predict guard | FIXED | `worker.py:310-312` `refuse_quarantine`; also `serving.py:163-165`, `_uri_to_local_path`. |
| S4 notification text | FIXED | An agent failure becomes the fixed `FAILURE_TEXT` in `trial.error`/`run.error`; the agent's own words go to `params["_agent_error"]`, which no API response or notifier reads (grep). Server-made failure messages (`fail_job`) are fixed strings. |
| S5 `error_code` allow-list | PARTIAL | Now `^[a-z][a-z0-9_]{2,63}$` plus scalar params cut to 200 chars (`service.py:497-540`), not an allow-list of known codes. The UI resolves any existing i18n key with free text params; a malicious agent can show a misleading localized message in its own workspace. Low. |
| S6 metrics / explain validation | FIXED | `_clean_metrics` (finite numbers only), `_clean_explain` rebuilds the exact shape; `params` bounded (depth 8, 300 keys, 2 MB) with reserved keys stripped. `_recipe` and similar display keys are still agent-settable (own workspace display only). |
| S7 conditional sweep/requeue | FIXED | `requeue_job`/`fail_job` are conditional UPDATEs. Plan `max_run_seconds` is still not applied to agent jobs (24 h cap `agent_job_max_seconds`): self-harm only (the agent holds its own slot). |
| S8 `compare_digest` non-ASCII | FIXED | `signing.py:46-52`. |
| S9 plan limit fail-open | FIXED | `plans.py:469-477`. |
| S10 audit rows | FIXED | created/rotated/revoked, claim, upload, finish, requeue, loss, `agent.auth_failed` (1 per IP per minute). |
| S11 copy-paste command | MOSTLY FIXED | Env file with 0600/icacls, `--cap-drop ALL`, `no-new-privileges`, version-tagged image. Not added: `--read-only`, memory/CPU limits. The token still sits in the pasted heredoc / PowerShell line, so it lands in interactive shell history (not in `ps` or `docker inspect`). Docs nit. |
| S12 https-only agent URL | FIXED | `agents/client.py:276-310`. |
| S13 re-check agent at job creation | FIXED | `runs/dispatch.py` `ensure_agent_usable` in both spawn paths. |
| S14 `public_base_url` in prod | FIXED | `api/compute_agents.py:86-96`; prod compose sets `PYCARET_PUBLIC_BASE_URL`. |

---

## 1. Upload gate middleware (`upload_gate.py`)

Holds. Details:
- The agent branch is `_AGENT_ROUTE = ^/api/v1/agent/` (prefix) but it is only reachable for gated methods and content types and only decides which credential the gate checks. It does not authorize anything: the route dependency `CurrentAgent` re-checks the token, and every job route re-checks `own_job`. The prefix is fail-closed (a future route under `/agent/` needs an agent token at the gate) and no other router uses it (`agent_tools` is `/agent-tools`, which does not match `^/api/v1/agent/`).
- Per-kind cap uses an anchored regex `^/api/v1/agent/jobs/[^/]+/artifacts/(model|onnx)/?$` against `scope["path"]`, the same string Starlette routes on, so gate and router cannot disagree. Checked: double slash (`/api//v1/...`, `//api/...`) does not start with `/api/v1/`, is not gated, and does not route (404, body unread); encoded `%2F` is decoded before both, so it fails the `[^/]+` and routes nowhere; `/./` and `/../` segments are not resolved by Starlette (404); upper-case path does not match and does not route; a trailing segment does not match `(model|onnx)/?$`; a trailing slash gets the same cap and then a 307 from Starlette. The unmatched cases fall back to the 8 MB default cap, which only matters for routes that do not exist.
- An agent token authorizes nothing else: it is read in exactly two places (`agents/auth.py`, `upload_gate.py:147-160`); `auth/deps.py` and the scope tables are untouched (the diff to `auth/scopes.py` only adds `SESSION_ONLY` for create/rotate). A bearer starting with `mlfa_` on any other gated route goes to `_check_credentials`, which JWT-decodes it and fails with 401.
- Failure counting: junk tokens count per client IP in bucket `agent-auth-fail` only (20 per 300 s), only on `/agent/*`, only after the token was found invalid; a valid agent on the same IP is never throttled. `client_ip` takes the 2nd entry from the right (prod hops=2: Caddy and nginx append), so a spoofed `X-Forwarded-For` does not move the bucket. IPv6 is collapsed to /64.
- Nit: a request with a junk token still does one indexed DB lookup before the limiter's 429 (the limiter is checked after the lookup so valid tokens are never counted). Same order of cost as login.
- Nit (pre-existing class): FastAPI parses a JSON body before it resolves dependencies, so `BodyCap` and the agent auth run after up to 8 MB (the nginx cap) of `/agent/events` JSON has been read and parsed. Every JSON route in the app has this property; the agent routes just add 6 more.

## 2. nginx location with `proxy_request_buffering off`

Works as intended, with a couple of limits:
- Auth before body: the gate (octet-stream/multipart/form) and the route dependency (any other content type) both run before the handler reads one byte; the handler then checks signature, Content-Length, job state and quota before `request.stream()`. An unauthenticated or unsigned request gets a 401/403 without the body being consumed; nginx stops and the connection closes.
- 520 MB is allowed to unauthenticated clients for as long as it takes the API to answer 401, which is immediate. Fine.
- Slowloris on the API: `client_body_timeout 300s` is a per-read idle timeout, not a total. A holder of a valid token plus signed URL for a running job can send one byte every 299 s and hold an API connection, an `_uploading` slot and an `agent-tmp` file for hours (until the 24 h job cap). It is one per agent, so bounded by the plan's agent count (free = 1). See S1.
- The agent location uses the same `X-Forwarded-For` as the others (hops=2 stays correct). `access_log off` keeps the signed query out of the log (nginx `error_log` may still print the request line for some errors; the signature is useless without the bearer token).
- Caddy has no body or time limits in front; the tail is as above.

## 3. Storage accounting and purge

- Parallel uploads: the quota check runs at the start with the declared length and again at the end with the real size, both against committed rows only. In-flight bytes of other agents of the same workspace are not reserved, so a pro/team workspace (5/25 agents) can overshoot the quota by up to (agents x 512 MB) in one burst. Bounded; self-inflicted (agents of one workspace). See S3.
- Refunds: derived, no counter. No double count (agent trials excluded from the trial sum), no negative.
- Purge safety: the only strings handed to `_delete_object` are `AgentArtifact.stored_path`, which the server builds as `agent-quarantine/<workspace>/<run>/<trial_id>-<kind>-<uuid12>.bin` from server-side ids (`trust.quarantine_key`, `agent_protocol.py:219`). Nothing in the agent's request (kind is allow-listed, artifact ids in `finish` must belong to the same job via `_own_artifact`) reaches a path. The agent cannot make the server delete a file outside its staging or quarantine paths.
- The old-file replacement in `_store_artifact` writes the new object first, then deletes the old, then commits; a failed commit leaves a dangling row pointing to a deleted file (harmless).

## 4. ONNX pool and sweep

- See N1: the pool is bounded in workers (1), not in queue length; one global queue per process; not per agent.
- The sweep (`scheduler.py` 30 s, plus `maybe_sweep` from claim) re-schedules all `pending` rows; `_onnx_inflight` de-duplicates within the process, so a restart is correctly resumed without duplicates. Each pending row is also re-queued after a crash. `sweep` loads every running/queued agent job in one query: fine now, grows linearly with active agent jobs.
- Child isolation: matches the docstring (see table above). No sockets in the child script; the network block is best-effort.

## 5. Events and heartbeat

FIXED as described. A requeued job keeps its `event_count`/`event_bytes` (cap is per job, not per attempt), which is the safe way round.

## 6. Other ways a malicious agent could affect others

- Cross-tenant access: none found. `own_job` requires `job.agent_id == agent.id` and run workspace == agent workspace, uniform 404; `data` goes through `authorize_upload` for the agent's workspace; the job payload carries no secrets (it is the run snapshot with the data path replaced by `agent-data`).
- Disk (see S3): the staging directory and the ONNX copies share the artifact volume with everything else. Per-agent serialisation bounds one workspace, but there is no global cap on concurrent uploads, so N free accounts can stage N x up to 512 MB at once.
- DB/thread load from long polls (see S2).
- A revoked agent with a long poll already running can still pass one `try_claim` for up to 25 s; the job it grabs is failed by the revoke or by the next sweep. No data exposure.

---

## SHOULD-FIX

1. S1: total upload time. Add an overall deadline and a minimum rate to `agent_upload` (for example abort when the upload runs longer than `max_bytes / 50 KB/s`, or 15 min), so a trickle cannot hold a connection, the `_uploading` slot and a staging file for hours. `agent_protocol.py:276-310`.
2. S2: limit concurrent `/claim` long polls to 1-2 per agent. The per-agent rate limit counts requests (600/min) but each claim can be held for 25 s, so one token can keep hundreds of polling coroutines, each running a DB session per second. `agent_protocol.py:94-113`.
3. S3: reserve in-flight upload bytes (a column or an in-memory per-workspace counter checked in `_check_upload_target`), and add a global cap on concurrent uploads and staged bytes across workspaces (for example 4 and a few GB) so open sign-up cannot fill the shared volume transiently.
4. `RLIMIT` / priority: lower the ONNX child's priority (`nice`) regardless of N1 so a single check never starves the API.
5. Owner decision on residual risk: the ONNX parse runs as the server's uid with read access to `/data/.secrets`. Either accept as documented (the only thing exposed is a native-parser bug), gate the check behind a setting that is off in prod, or run it from a separate container with no secrets mounted. The server only re-serves the file, so skipping the parse (serve as "unverified") loses little.
6. S5: allow-list `error_code` against known `agent_*` codes (and keep params to numbers) so an agent cannot trigger arbitrary i18n templates in its workspace.
7. S11 docs: also add `--read-only`, `--memory`, `--cpus` to the command; tell users to delete the pasted command from shell history or use `read -s`.
8. S7: apply the plan's `max_run_seconds` (free 1 h) to agent jobs in `sweep` (today 24 h for everyone).
9. `agents/auth.py:93-124`: do the failure-limiter check (peek) before the DB lookup once an IP is already over the limit, so a banned scanner stops costing one DB query per request. A valid token from that same IP would then also be refused; accept this only if you can live with it. Probably leave as is.
10. Audit: `_last_failure_audit` is cleared wholesale at 2000 entries (`agents/auth.py:68-70`), which lets a rotating-IP scanner write one audit row per request; use an LRU or a size-bounded dict.

## Not reviewed
Tests were not run. `tests/test_compute_agents_hardening.py` was only read where it touches N2. The web UI and the agent client were read only for the https and token handling. Prod Caddy/nginx beyond the repo's `infra/` files was not seen (body and timeout settings at the VPS level are unverified).
