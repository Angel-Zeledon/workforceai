# design-pipedag (WAVE12-PIPEDAG) — DAG pipelines, runs, triggers, CI/CD, interop

Branch `feat/studio-v2-pipedag` (base int20 dc771df7). Own implementation from the behaviour described in public docs of
SageMaker Pipelines / Vertex (KFP) / Azure ML / Databricks Workflows / ZenML / Kubeflow. No code or text copied. No new
runtime dependency in the server (PyYAML is already a transitive dependency of the server; see report). Airflow / Prefect
packages are thin `httpx` clients (httpx BSD-3) with `apache-airflow` / `prefect` as OPTIONAL extras (Apache-2.0) imported lazily.

## 1. What exists (checked) and how it is extended

| Existing | Where | Use |
|---|---|---|
| Linear Pipeline Studio (`PipelineSpec`: steps + model selection, versioned) | `api/pipeline_specs.py`, `db/models.py:637` | A DAG `train` step (mode `automl`) points at a PipelineSpec family and dispatches it with `runs.dispatch.dispatch_run`. Nothing of the linear studio changes. |
| Scheduler (APScheduler in the API, `ScheduledJob`) | `scheduler.py`, `api/schedules.py` | New `ScheduledJob.kind="pipedag_run"` (handler in `JOB_HANDLERS`) is the **schedule trigger**. Created only through the trigger API. **Leader lock added** (below). |
| Guarded retrain (champion vs challenger on same holdout, margin, promote or open approval) | `retraining.py` (`score_same_holdout`, `_promote`, `current_model_metrics`) | `evaluate` (gate) and `deploy` / `approval` steps reuse these helpers. `_promote` gets one optional kwarg `existing_rmv_id` so `register` + `deploy` do not create two registry versions. |
| Model approvals | `model_approvals.py` | `approval` step opens the request (paused challenger) and WAITS; `deploy` verifies/promotes. |
| Webhooks (outgoing, HMAC) | `webhooks.py` | `notify` step fires `pipeline.notify`; runs fire `pipeline_run.succeeded|failed`. |
| Drift alerts | `drift_monitor.evaluate_drift_report` | New alert opened -> `triggers.on_drift_alert(...)` (drift trigger). |
| Data refresh | `data_refresh.run_after_refresh` | Changed, not held, refresh -> `triggers.on_data_arrival(...)` (data trigger). |
| Git repositories (PAT, export only) | `api/git_repos.py` | A `git_push` trigger binds a `GitRepository`; the push webhook endpoint of the trigger receives GitHub/GitLab pushes. The platform still never clones or executes repo code itself (see custom jobs). |
| Compute agents | `agents/` | Custom code runs ONLY on a compute agent, through the `CustomJobBackend` interface (DLTRAIN). |
| Lineage table + `record_lineage` | `api/connections.py` | Each run writes edges `data_source -> pipeline_run (consumed)`, `pipeline_run -> run (orchestrated)`, `run -> registered_model_version (produced)`, `pipeline_run -> deployment (deployed)`. Through the `LineageSink` interface (dataval). |

Not found: any DAG, run table, trigger table, leader lock, YAML pipelines. All new, additive (new tables only; one new
optional kwarg in `retraining._promote`; one hook line each in drift / data refresh).

## 2. Definition (as code and as UI)

Pipeline = named object in a workspace with immutable **versions**. A version stores the normalized `spec` JSON, its sha256
(`spec_hash`) and the source (`ui|yaml|sdk|git`). Runs snapshot the spec they started from.

```yaml
name: churn-weekly
description: weekly refresh, train, gate, approve, deploy
params:                       # run parameters (typed, defaults)
  data_source_id: {type: string, required: true}
  min_auc: {type: number, default: 0.8}
steps:
  - id: load
    type: data_load           # refresh a data source (or only read its active snapshot)
    params: {data_source_id: "{{ params.data_source_id }}"}
  - id: validate
    type: validate            # dataval interface (suite id)
    needs: [load]
    cache: {enabled: true}
  - id: train
    type: train               # mode automl (PipelineSpec) | custom (CustomJobBackend)
    needs: [validate]
    params: {mode: automl, pipeline_spec_id: "...", data_source_id: "{{ params.data_source_id }}"}
    retry: {max_attempts: 2, backoff_seconds: 30}
    timeout_seconds: 3600
  - id: gate
    type: evaluate
    needs: [train]
    params: {run_from: train, metric: AUC, min: "{{ params.min_auc }}", champion_deployment_id: "...", margin: 0.01}
  - id: register
    type: register
    needs: [gate]
    when: "{{ steps.gate.output.passed }}"
    params: {from: train, model_name: churn}
  - id: approve
    type: approval
    needs: [register]
    params: {deployment_id: "...", from: train, register_from: register}
  - id: deploy
    type: deploy
    needs: [approve]
    params: {deployment_id: "...", from: train, approval_from: approve, register_from: register}
```

Step types (catalogue returned by `GET .../step-types`, also drives the UI palette):
`data_load`, `validate`, `prepare`, `train`, `evaluate`, `register`, `approval`, `deploy`, `python` (git repo function on a
compute agent), `batch_predict`, `notify`, `condition`, `foreach` is not a type but a step modifier.

Common step fields: `id` (`[a-z][a-z0-9_]{0,39}`), `name?`, `type`, `needs[]`, `params{}`, `when` (expression; false -> status
`skipped`; a skipped step does not block dependants unless `needs_success: true`... default: dependants of a skipped step run
only if they have no hard data reference to it; v1 rule: a dependant runs when every `need` is `succeeded|cached|skipped`),
`foreach` (expression to a list: fan-out, one instance per item with `item` and `index`; outputs collected as a list =
fan-in for dependants; `max_parallel`), `retry{max_attempts<=10, backoff_seconds, backoff_factor<=10, max_backoff_seconds}`,
`timeout_seconds` (<= 7 days), `cache{enabled, ttl_seconds?}` (only types without side effects: `validate`, `prepare`,
`train`, `evaluate`, `python`), `on_failure: fail|continue`.

Expressions: `{{ ... }}` over `params.*`, `steps.<id>.output.*`, `steps.<id>.status`, `item`, `index`, `run.id`. A value that is
exactly one `{{ }}` keeps its type. The evaluator is a whitelisted AST walker (literals, names, attribute/subscript, comparison,
`and/or/not`, `in`, + - * / %, a few pure functions `len abs min max round int float str bool`). No calls to anything else, no
dunder access, depth/size caps.

Validation (`POST /orchestration/validate`, and on every write): duplicate ids, unknown type, unknown `needs`, cycles
(Kahn), unknown param keys for typed params, missing required params, bad expressions (parsed, not run), `cache` on a side-effect
type, size caps (steps <= `max_pipeline_steps`), id charset. Errors are `{code, step_id?, params}` with stable codes.

YAML <-> JSON: server accepts `yaml` text (safe_load only, 256 KB cap, no anchors expansion beyond a node cap) or `spec`.
`export?format=yaml` emits canonical YAML. Python SDK: `Pipeline` builder + `@pipeline` / `@python_step` decorators produce the
same dict; `PyCaret.pipelines.apply(...)` posts it (a new version only when the hash changed -> idempotent "apply").

## 3. Execution

* In-process executor (consistent with the in-process scheduler): `pipedag/engine.py`. A run is a row; each step instance a
  `pipedag_step_runs` row. `execute_run(run_id)` is **resumable and idempotent**: it re-reads persisted step states, computes the
  ready set, runs ready steps in a thread pool (`max_parallel` per run, default 4, hard cap 16), persists after every
  transition and heartbeats the run row. A crashed/stopped process leaves `running` rows with a stale heartbeat; `adopt_stale`
  (called by a system sweep job and at startup) claims them with a CAS on `owner`/`heartbeat_at` and calls `execute_run` again,
  so a restart does not lose runs and two replicas cannot both execute one run.
* Waiting steps (`approval`, long `train`) are polled by the same loop; a run with only waiting steps is `waiting` and is advanced
  by the sweep (every 20 s) — no thread is held while waiting for a human.
* Retry: per step, attempt counter, exponential backoff (sleep via cancellable `Event.wait`). Timeout: handler gets a `StepContext`
  with `deadline` and `cancelled()`; the executor stops waiting at the deadline, marks the attempt `timeout` and the handler is
  asked to cancel (training run is cancelled through the orchestrator cancel). Cancel: run `cancel` sets a flag; running steps are
  asked to stop, pending ones become `cancelled`.
* Cache: key = sha256(type, handler `cache_fingerprint(params)` (e.g. active snapshot id of a data source, PipelineSpec family+version),
  the resolved params, `CACHE_SCHEMA=1`). Table `pipedag_cache` (workspace, key unique, output JSON, ttl, hits). A hit writes
  the step as `cached` with the stored output and a pointer to the original step run. `POST .../cache/clear` for a pipeline.
* Rerun from a failed step: `POST /orchestration/runs/{id}/rerun {from_step?}` creates a new run (`rerun_of`), same version
  snapshot and params, copies the already succeeded upstream step runs as `reused`, and re-runs `from_step` (default: every failed
  step) and all its descendants.
* Per-step logs: bounded text per step run (256 KB, newest kept), artifacts list (`[{kind, id, label}]` linking to runs,
  registry versions, approvals, datasets, deployments).
* Lineage: `LineageSink` (default writes to `lineage`; dataval can replace it) at run end and when a step produces an entity.
* Limits (evaluation account caps, new keys in `config.PlanLimits`): `max_pipelines` 5, `max_pipeline_steps` 20,
  `max_pipeline_runs_per_day` 20, `max_pipeline_triggers` 5, `max_pipeline_parallel` 4. `None` = unlimited (licensed install).
  Checked in `billing/account_limits.py` helpers (coded 402 errors `pipeline_limit_reached`, `pipeline_too_many_steps`,
  `pipeline_runs_per_day_reached`, `pipeline_trigger_limit_reached`).

### Interfaces (thin, for integration with parallel branches)

`pipedag/interfaces.py`:
* `ValidationBackend.run_suite(db, workspace_id, suite_id, data_source_id|dataset_id) -> {passed: bool, summary, report_id?}` —
  default `NullValidationBackend` raises `pipeline_validation_unavailable` (DATAVAL branch registers the real one with
  `set_validation_backend`). A `schema` fallback (columns/rows/null-rate/min-max checks written inline in the step params) is built
  in so the step is useful without the suite store.
* `CustomJobBackend.submit(db, workspace_id, agent_id, spec) -> external_id`, `.poll(external_id) -> {state, output?, logs?, error?}`,
  `.cancel(external_id)` — default raises `pipeline_custom_jobs_unavailable` (DLTRAIN registers the real one). Used by `train` mode
  `custom` and by `python` steps. Server never runs repo code itself.
* `LineageSink.edge(db, ws, source_kind, source_id, target_kind, target_id, relation, meta)` — default = `record_lineage`.
Integration note for the controller: `set_*_backend` calls belong in the DATAVAL / DLTRAIN modules' import-time registration.

## 4. Triggers

`pipedag_triggers` rows (kinds): `schedule` ({cron}|{interval_seconds}, UTC; backed by a `ScheduledJob` of kind `pipedag_run`,
min interval = the existing plan cap `min_schedule_seconds`), `data_arrival` ({data_source_id, min_interval_seconds?}),
`drift_alert` ({deployment_id?} any deployment of the workspace if absent), `webhook` (generic POST with a secret token; JSON body
may carry run params under `params` if the trigger allows `accept_params`), `git_push` ({repo_id, branches[], provider: github|gitlab|gitea,
paths[]?}). Each trigger holds `params` (default run params) and a de-bounce (`min_interval_seconds`, default 60) so an alert storm
starts one run. Secrets: random 32 bytes urlsafe shown once; stored as sha256; GitHub `X-Hub-Signature-256` HMAC needs the raw
secret so for `git_push` the secret is stored **encrypted** (`crypto.encrypt`, as webhooks) and compared with `hmac.compare_digest`.
Public endpoint (no user auth, secret instead, rate limited, body cap 1 MB): `POST /orchestration/hooks/{trigger_id}`; always
answers 202 with `{run_id}` or 200 `{ignored: reason}` (branch/path filter, de-bounce) and 401/404 with a uniform body.
Fired runs carry `trigger_kind`, `trigger_ref` (alert id, commit sha, delivery id).

### CI/CD for ML (git push)
`git_push` trigger: push to a listed branch -> run with params `{git_sha, git_branch, git_repo}`. The pipeline typically has a
`python` step (`entrypoint: tests` on an agent) then train / evaluate vs champion / approval. Because `approval` opens a request
the champion stays untouched until a human approves. Templates (`export?format=github-actions|gitlab-ci`): workflow files that on push
call the trigger URL or run the CLI/SDK (`python -m pycaret_client.pipelines run ... --wait`), check the exit code, and print the
run URL. Both templates take `PYCARET_URL`/`PYCARET_TOKEN` secrets.

### Scheduler leader lock (inventory gap fix)
Table `scheduler_leases(name PK, holder, expires_at, acquired_at)`. `scheduler_lock.acquire(name, holder, ttl)` is a compare-and-set
(single UPDATE guarded by `holder = me OR expires_at < now`, INSERT when absent, unique-violation = lost) that works on SQLite and
Postgres. Every user-schedule tick (`_add_to_scheduler` wraps the handler with `leader_gate`) first calls `acquire("scheduler", PROCESS_ID, ttl)`;
non-leaders skip the tick and log at debug. A lease heartbeat job every `ttl/3` keeps leadership with a live process; a graceful
shutdown releases it; a crash loses at most `ttl` (default 60 s, `PYCARET_SCHEDULER_LEASE_SECONDS`). Defence in depth: a
per-tick claim `scheduler_ticks(job_id, slot)` unique row (slot = fire time rounded to the second) makes a tick idempotent even
when two processes briefly both believe they lead (`leader_gate` inserts and skips on conflict). Disable with
`PYCARET_SCHEDULER_LEADER_LOCK=false` (single-replica). `GET /workspaces/{ws}/orchestration/scheduler` shows who leads (admin only).
System jobs that are already idempotent keep running on every replica.

## 5. Interop (code generators, `pipedag/codegen.py`)

* `airflow`: a Python DAG file (`DAG`, `PythonOperator`-free: uses `PyCaretRunPipelineOperator` from `airflow-provider-pycaret`
  when present, otherwise an inline `@task` using `httpx`) that triggers the pipeline and waits. Also a **per-step expansion**
  variant (`airflow-steps`): one operator per step mirroring `needs`, each calling `POST .../runs` with a `only_steps`-less
  full run is not possible, so per-step export maps each step to a `PyCaretStepOperator` that runs the pipeline in "external" mode
  is NOT built; instead `airflow` exports the *trigger-and-wait DAG* plus a task-group listing of the steps for readability.
  (Honest scope: external orchestrators trigger the platform run; they do not re-implement our step semantics.)
* `prefect`: a flow file calling `pycaret_prefect.run_pipeline` task.
* `kubeflow`: KFP v2-compatible pipeline spec YAML (`pipelineInfo`, `root.dag.tasks` with `dependentTasks`, one container
  component per step that calls the platform API; `deploymentSpec.executors`), generated structurally; validated by tests as YAML
  with the expected keys (we do not run KFP).
* `yaml`: canonical definition. `github-actions`, `gitlab-ci`: CI templates.
All generators are pure functions `(spec, ctx) -> str`, deterministic (stable key order), with no secrets inside (tokens by env/secret reference).

Packages (thin HTTP clients, no server import): `packages/airflow-provider-pycaret` (operator, sensor, hook, trigger-and-wait),
`packages/prefect-pycaret` (tasks `trigger_pipeline`, `wait_for_run`, flow `run_pipeline`). Both depend only on `httpx`; the
framework import is lazy/optional so tests run without Airflow/Prefect installed (stubs).

## 6. API (all under /api/v1, tag `orchestration`)

```
GET  /workspaces/{ws}/orchestration/step-types
POST /orchestration/validate                          {spec?|yaml?}
GET  /workspaces/{ws}/orchestration/pipelines        ?q=&limit=&offset=
POST /workspaces/{ws}/orchestration/pipelines        {name, description?, spec?|yaml?, note?, source?}
GET|PATCH|DELETE /orchestration/pipelines/{id}       PATCH {name?, description?, enabled?}
GET  /orchestration/pipelines/{id}/versions          POST {spec?|yaml?, note?}  (no-op 200 when hash unchanged)
GET  /orchestration/pipelines/{id}/versions/{n}      ?format=json|yaml
GET  /orchestration/pipelines/{id}/export            ?format=yaml|airflow|prefect|kubeflow|github-actions|gitlab-ci&version=
POST /orchestration/pipelines/{id}/runs              {params?, version?}  -> 202 run
POST /orchestration/pipelines/{id}/cache/clear
GET  /workspaces/{ws}/orchestration/runs             ?pipeline_id=&status=&trigger_kind=&limit=&offset=
GET  /orchestration/runs/{id}                        run + steps[]  (step: key, base_id, index, type, status, attempt, started_at, finished_at, duration_ms, cache_hit, output, error, error_code, error_params, artifacts, depends_on)
GET  /orchestration/runs/{id}/steps/{key}/logs
POST /orchestration/runs/{id}/cancel
POST /orchestration/runs/{id}/rerun                  {from_step?, params?}
GET  /orchestration/pipelines/{id}/triggers          POST {kind, config, params?, enabled?, min_interval_seconds?}
PATCH|DELETE /orchestration/triggers/{id}            POST /orchestration/triggers/{id}/rotate-secret
POST /orchestration/hooks/{trigger_id}               (secret auth, public)
GET  /workspaces/{ws}/orchestration/scheduler        leader status (admin)
GET  /workspaces/{ws}/orchestration/limits           usage vs caps
```
Authz: viewers read; workspace writers define/run/trigger; delete requires admin; demo accounts cannot write (same helper as other
modules). Run status values: `queued running waiting succeeded failed cancelled`. Step status: `pending running waiting succeeded
failed skipped cached cancelled reused`. Webhook events: `pipeline_run.started|succeeded|failed|waiting`.

## 7. Web UI

Page `/workspaces/:ws/pipelines` (list + runs + triggers tabs) and `/workspaces/:ws/pipelines/:id` (editor / runs / triggers /
export). Visual DAG editor without a graph dependency: SVG canvas, nodes laid out by layer (`layoutLayers` pure function,
unit tested), palette from `step-types`, click node -> side form (type specific params, needs, when, retry, timeout, cache),
connect by choosing `needs`, YAML tab (two-way: edit text -> validate -> graph), live validation from the server. Run view colours
nodes by status, polls every 3 s while active, click a node for output, error, logs, artifacts; buttons cancel / rerun from this step.
en + es strings in `automation.json` under `pipelines.*` and codes in `errors.json`.

## 8. Tests (written, run at the end by the controller)
pytest: spec/validation/expression (pure), engine (fake step handlers: order, parallel, when, foreach, retry, timeout, cache,
rerun, cancel, resume after crash), real steps against the test app (data_load, evaluate gate with stored metrics, register, approval/
deploy flow with the real approval tables, notify), triggers (schedule via handler, drift, data, webhook auth/debounce, git push
GitHub HMAC + GitLab token + branch filter), leader lock (two holders, expiry, release, tick claim, gate wrapping), codegen
(structure + determinism + python `compile()` of the Airflow/Prefect output + YAML load of KFP/CI), API (authz, limits, errors),
`test_error_codes.py` + `test_public_api.py` additions. Packages: pytest with stubbed Airflow/Prefect. Web: vitest for layout,
YAML <-> graph, page smoke. No VPS run.

## 9. Out of scope / honest limits
* Steps run in the API process (as the existing scheduler and orchestrator do): no separate worker fleet; `python`/custom code only on compute agents, and only once DLTRAIN registers its `CustomJobBackend` (until then the step fails with `pipeline_custom_jobs_unavailable`).
* `validate` uses DATAVAL's suite store once registered; before that only the inline schema checks.
* Kubeflow/Airflow/Prefect exports delegate to the platform run (orchestrator triggers ours); they are not a re-implementation of our steps in the foreign engine.
* A wait for a human approval is a poll of the approval row (<=20 s lag).
