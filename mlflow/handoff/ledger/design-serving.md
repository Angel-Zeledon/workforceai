# design-serving: model serving at endpoint parity (WAVE 12)

Branch `feat/studio-v2-serving` (from int20 `dc771df7`), worktree `.worktrees/sv2-serving`.
Parity target: SageMaker real-time / async endpoints, Vertex endpoints, Azure ML online endpoints, Databricks Model
Serving, KServe. Own implementation from the behaviour described in public docs; no `mlflow` dependency, nothing copied.

## What already exists (extended, not duplicated)

| Piece | Today | What this branch does with it |
|---|---|---|
| `serving.py` `DeploymentRegistry` | In-process LRU of cloudpickled pipelines, `predict(slug, path, rows)`, p50/p95 of last 100 calls | Stays the default backend ("in-process"). The runtime reuses its loader (`_load`, `conform_input`, `predict_typed`) so both paths answer the same contract. |
| `api/deployments.py` `_execute_prediction` | auth, caps, text/image, challengers, logs, metrics | Unchanged contract. The three model calls (champion, split challenger, input columns) go through `serving_ops.gateway.resolve(db, d)` which picks in-process or the dedicated runtime. Logging, metrics, decision rule, challenger logs stay in the gateway. |
| `challengers.py` (shadow / split / paused, compare, promote, former champion) | Manual A/B and shadow | Rollouts drive it: canary = growing `split_percent` of an existing challenger, then `promote_now`; blue/green = warm check + `promote_now`; rollback = pause the challenger or promote the former champion back. Shadow (mirror) stays the challenger `shadow` mode; shadow copies of a dedicated deployment are scored on its runtime too. |
| `monitoring` `AlertRule` + `MetricPoint` | threshold alerts on metric points | SLO breaches write a `slo_breach` metric point (1/0) so any existing alert rule (Slack/email/webhook) can page on it, plus webhooks `deployment.slo_breached` / `deployment.slo_recovered`. |
| `PredictionLog` (`source` column) | online / batch / schedule | New sources `async` and `stream`. The runtime writes rows itself for direct calls. |
| Job queue (`jobs` + Redis / in-process executor, worker `_HANDLERS`) | batch files etc. | New job kind `async_predict` (queue `default`, same claim loop). |
| `exports/serving/templates.py` (HPA/Knative in the export kit) | exported kit only | Kept; the platform now renders per-runtime k8s / compose manifests from stored scaling settings (`serving_ops/manifests.py`). |
| Helm chart, compose prod | api/worker/web | New `serving` values + `serving-runtime.yaml` template (Deployment, Service, HPA or KEDA ScaledObject per group, GPU); compose profiles `serving` (replicas) and `streams`. |
| `onnx_sandbox` service + client | separate process behind a token | Same pattern for the runtime: internal HTTP, shared token, coded errors. |
| `services/deployment-runtime/README.md` | stub | Points to the real runtime (`pycaret_server.serving_runtime`). |

## Pieces

### 1. Standalone runtime (`pycaret_server/serving_runtime/`)
`python -m pycaret_server.serving_runtime` / `pycaret-server serving-runtime` (same image as the API).
Modes: `--runtime-id <id>` (reads its deployments from the DB every 30 s and preloads them), `--manifest file.json`
(`{"models":[{"key","path","deployment_id"?,"batching"?}]}`), `--pool` (loads whatever the gateway asks, compose default).
HTTP (default port 8040):
- `GET /healthz` liveness; `GET /readyz` 200 when every preloaded model is loaded, else 503.
- `GET /metrics` Prometheus text (own writer, no dependency): `mymlflow_serving_requests_total{model,status}`,
  `mymlflow_serving_rows_total{model}`, `mymlflow_serving_request_duration_seconds` histogram `{model}`,
  `mymlflow_serving_errors_total{model,code}`, `mymlflow_serving_inflight_requests`, `mymlflow_serving_batch_rows`
  histogram, `mymlflow_serving_models_loaded`, `mymlflow_serving_log_dropped_total`, `process_start_time_seconds`.
  Token-protected unless `PYCARET_SERVING_METRICS_OPEN=true` (Helm sets it: ClusterIP only).
- `GET /v1/models` (token) loaded models + input columns.
- `POST /v1/predict` (token, gateway) `{"model": key, "path": path, "rows": [...], "batching"?: {...}}`
  -> `{"predictions", "latency_ms", "ignored_columns", "input_columns"}`. Errors `{"error": {"code","message","params"}}`
  (422 schema codes `predict_missing_columns` / `predict_missing_values` / `predict_invalid_value`, 404 `model_unknown`,
  500 `prediction_failed`). A new `path` for a known key swaps the model (promotion).
- `POST /v1/models/{key}/predict` (token, direct in-cluster callers) same answer; writes `PredictionLog` (background
  writer, bounded queue, drops counted) when the key has a `deployment_id` and a DB is configured.
- `POST /v1/models/{key}/load` `{path}` / `DELETE /v1/models/{key}` (token).
Model interface (`serving_runtime/models.py`): `Predictor.predict_rows(rows) -> list[dict]`, `input_columns()`.
Default loader = the existing cloudpickle pipeline loader. **DLTRAIN integration note:** a `python_function` /
framework package loader (their `agents/package_loader.py`) plugs in as another `ModelLoader` keyed by manifest
`flavor`; the runtime never loads quarantined artifacts (`refuse_quarantine` is kept).
Multi-model: one runtime holds many models (LRU, `max_models`, default 20); `predict` routes by key.
Dynamic batching (`serving_runtime/batcher.py`): per model, opt-in; requests queued for up to `window_ms` or
`max_rows`, scored as one frame, split back; a failing batch is retried per request so one bad request never fails others.

### 2. Gateway (`serving_ops/gateway.py`)
`resolve(db, d) -> ServingTarget` once per request (thread-safe afterwards). In-process -> registry. Dedicated ->
`POST {url}/v1/predict` with the token (httpx, connect 2 s, read `serving_runtime_timeout_seconds`).
Runtime down: `fallback_in_process` (default on) answers in-process and counts `fallback`; otherwise 503
`serving_runtime_unavailable` (504 `serving_runtime_timeout`). Runtime URL: launcher `process` -> the child it spawned;
`external` -> `PYCARET_SERVING_RUNTIME_URL_TEMPLATE` (`http://serving-{name}:8040`; compose: `http://serving:8040`).
URLs never come from users (no SSRF). Opt-in per deployment; in-process stays the default for small installs.
Launcher `process` (`serving_ops/launcher.py`): one local child per runtime on a free port, started on demand and on API boot.

### 3. Scaling (stored per runtime, applied by the orchestrator)
`serving_runtimes` rows: `min_replicas`, `max_replicas`, `scale_to_zero`, `autoscale_metric` (`cpu|rps|latency`),
`autoscale_target`, `gpu`, `gpu_count`, `cpu`, `memory_mb`, `max_models`. Rendered by
`GET /serving-runtimes/{id}/manifests?format=kubernetes|compose`: Deployment + Service + HPA (autoscaling/v2: CPU
utilisation, or Pods metric `mymlflow_serving_requests_per_second` / `mymlflow_serving_p95_seconds` through
prometheus-adapter) or a KEDA `ScaledObject` (min 0) for scale-to-zero, GPU `nvidia.com/gpu` limits; compose: service with
`deploy.replicas`. Helm `serving.groups[]` does the same from values. Cold start (scale to zero): first request waits
for a pod (model load: seconds to minutes); with the in-process fallback the gateway answers meanwhile.
Batching settings live on the deployment (`deployment_serving`).

### 4. Rollouts (`serving_ops/rollouts.py`, extends challengers)
`deployment_rollouts`: strategy `canary` (steps e.g. `[10, 25, 50]`, each step held `step_seconds`, then promote,
then a verify bake) or `blue_green` (warm check, switch all traffic at once, verify bake). Guard: `max_error_rate`,
`max_p95_ms`, `min_requests` (defaults from the deployment SLO). Checked by the serving tick (every 30 s):
canary steps read the challenger's served `ChallengerLog` rows since the step started; verify reads `PredictionLog`
since the switch. Breach -> automatic rollback (challenger paused at 0 %, or the former champion promoted back),
webhook `deployment.rollout_rolled_back`. Manual: pause / resume / advance / rollback. One active rollout per
deployment. Canary steps must fit the evaluation split cap (`max_split_percent`); the final 100 % is a promotion.
Start needs a workspace admin and, when model approvals are on, an approved model (same rule as split traffic).

### 5. Async and streaming inference
Async: `POST /deployments/{slug}/predict-async` (same auth as predict, credentials required) `{rows, callback_url?}`
-> 202 `{id, status, status_url, callback_secret?}`; job `async_predict` scores with the champion, logs
(`source=async`), stores the result (24 h), POSTs the callback signed `X-Mymlflow-Signature: sha256=<hmac>` (public
destinations only). Poll `GET /async-predictions/{id}`; list per deployment.
Streaming (`serving_ops/streams/`): `stream_consumers` per deployment, kinds `platform` (the platform Redis, stream names
forced under `mymlflow:ws:<workspace>:`), `redis_streams` (external Redis, consumer group, XREADGROUP/XACK/XADD) and
`kafka` (confluent-kafka, Apache-2.0, optional extra `kafka`). Input message: `{"rows":[...]}`, `{"row":{...}}`, an
object (one row) or a list of objects. Output: output stream/topic message
`{"input_id","request_id","deployment","predictions","model","error"?}` and always the prediction table
(`PredictionLog source=stream`). At-least-once (ack after write). Hosts must be public or listed in
`PYCARET_STREAM_ALLOWED_HOSTS`; secrets encrypted (Fernet). Runner: `pycaret-server stream-consumers` (DB leases, so
several runners never double-consume a consumer); compose profile `streams`.

### 6. SLOs, alerts, load test
`deployment_serving`: `slo_p95_ms`, `slo_error_rate`, `slo_window_seconds` -> state `ok|breach|no_data` with
p50/p95/p99/error rate/requests from the window's logs (`GET /deployments/{id}/serving`). Transition alerts as above.
Load test: `POST /deployments/{id}/load-test {requests, concurrency, rows?}` -> `{p50,p95,p99,mean,max,rps,errors}`
(through the real backend, not logged, capped); CLI `pycaret-server load-test <url>` and SDK `load_test()` for end to end.

### 7. Multi-model endpoints
A runtime serves every deployment attached to it. `POST /serving-runtimes/{id}/predict {model: <slug>, rows}`
(one URL for many small models, SageMaker "target model" style) runs the normal prediction path of that deployment.

## Data model (migration `b8d2f4a6c1e3`, after `f1a3c5e7b9d2`)
`serving_runtimes`, `deployment_serving`, `deployment_rollouts`, `async_predictions`, `stream_consumers`
(module `serving_ops/models.py`, own namespace like `llm_endpoints/models.py`). Reversible; SQLite + Postgres.

## REST (tag `serving`, `/api/v1`)
```
GET/POST   /workspaces/{ws}/serving-runtimes                 list (+deployments, limits) / create (admin)
GET/PATCH/DELETE /serving-runtimes/{id}                      detail / change (admin) / delete (admin, 409 in use)
GET        /serving-runtimes/{id}/health                     live probe of the runtime
POST       /serving-runtimes/{id}/start | /stop              process launcher only (admin)
GET        /serving-runtimes/{id}/manifests?format=          kubernetes | compose (text/yaml)
POST       /serving-runtimes/{id}/predict                    multi-model call {model: slug, rows}
GET/PUT    /deployments/{id}/serving                         config + runtime + SLO status + rollout / set (writer)
GET/POST   /deployments/{id}/rollouts                        history / start (admin)
POST       /rollouts/{id}/pause|resume|advance|rollback      (writer; advance admin)
POST       /deployments/{slug}/predict-async                 202
GET        /async-predictions/{id}                           poll
GET        /deployments/{id}/async-predictions               list
GET/POST   /deployments/{id}/stream-consumers                list / create (writer)
GET/PATCH/DELETE /stream-consumers/{id}                      (writer)
POST       /stream-consumers/{id}/start | /stop              (writer)
POST       /deployments/{id}/load-test                       (writer, rate limited)
```

## Evaluation caps (`PlanLimits`)
`max_serving_runtimes` 1, `max_runtime_replicas` 1, `max_stream_consumers` 2, `max_async_pending` 20,
`max_load_test_requests` 200 (GPU flag refused while `gpu` is false). Shown on Usage & limits.

## UI (en + es)
Deployment > new "Serving" tab: where it runs (in-process / dedicated runtime + status), runtime scaling, batching,
SLO card with live p50/p95/p99/error rate, rollout card (start canary / blue-green on a challenger, progress, pause,
rollback), async + streaming cards (consumers list, add form), load test card. Workspace settings > Serving runtimes.
HelpTips for every new term.

## Not in this cut
- The platform does not call the Kubernetes API (manifests are rendered; Helm / GitOps applies them). The process
  launcher runs one child per runtime (no replicas on a single host; compose replicas do that).
- Async/stream requests are answered by the champion only (no split/shadow on those paths).
- Streaming exactly-once; Kinesis/SQS connectors (the source interface is three methods; next step).
- gRPC / Triton protocol.

## Open questions for the owner
1. Evaluation: allow 1 dedicated runtime on the shared host, or 0 (in-process only)?
2. `fallback_in_process` on by default (never fails, but a big model may load into the API) — keep?

## API contract (fixed; UI, SDK, MCP and docs follow it)

ServingRuntime:
`{id, workspace_id, name, min_replicas, max_replicas, scale_to_zero, autoscale_metric ("cpu"|"rps"|"latency"),
autoscale_target (number|null), gpu, gpu_count, cpu (number, cores), memory_mb, max_models, status
("unknown"|"ready"|"starting"|"unreachable"|"stopped"), status_detail (string|null), checked_at, created_at,
deployments: [{id, endpoint_slug, status}]}`
`GET /workspaces/{ws}/serving-runtimes` -> `{items: ServingRuntime[], launcher: "external"|"process",
limits: {max_serving_runtimes: int|null, max_runtime_replicas: int|null, gpu_allowed: bool, runtimes: int}}`.
Create/PATCH body: any of `name` (slug `[a-z0-9-]{1,40}`), `min_replicas`, `max_replicas`, `scale_to_zero`,
`autoscale_metric`, `autoscale_target`, `gpu`, `gpu_count`, `cpu`, `memory_mb`, `max_models`.
Health `GET /serving-runtimes/{id}/health` -> `{status, ready: bool, models_loaded: int|null, detail: string|null, checked_at}`.

DeploymentServing `GET /deployments/{id}/serving` ->
```
{deployment_id,
 config: {mode: "in_process"|"dedicated", runtime_id: string|null, fallback_in_process: bool,
          batching: {enabled: bool, max_rows: int, window_ms: int},
          slo: {p95_ms: number|null, error_rate: number|null (0..1), window_seconds: int}},
 runtime: ServingRuntime|null,
 slo: {state: "off"|"no_data"|"ok"|"breach", window_seconds, requests, error_rate, p50_ms, p95_ms, p99_ms,
       targets: {p95_ms, error_rate}, breached_at: string|null},
 rollout: Rollout|null,            // the active one, else the latest
 last_load_test: LoadTestReport|null,
 launcher: "external"|"process"}
```
`PUT /deployments/{id}/serving` body = partial `config` (same keys, nested `batching` / `slo`) -> same as GET.

Rollout:
```
{id, deployment_id, challenger_id, challenger_pipeline_id, champion_pipeline_id,
 strategy: "canary"|"blue_green", steps: int[], step_index: int, current_percent: int, step_seconds: int,
 step_started_at, state: "running"|"paused"|"verifying"|"completed"|"rolled_back"|"cancelled",
 guard: {max_error_rate: number|null, max_p95_ms: number|null, min_requests: int},
 last_check: {requests, error_rate, p95_ms, at}|null,
 reason: null|"error_rate_above_guard"|"latency_above_guard"|"manual"|"challenger_removed"|"promotion_failed",
 history: [{at, event: "started"|"step"|"promoted"|"completed"|"rolled_back"|"paused"|"resumed", percent?: int, detail?: string}],
 created_by, created_at, finished_at}
```
`POST /deployments/{id}/rollouts` body `{challenger_id, strategy, steps?: int[] (canary, 1..99 ascending, default
[10,25,50]), step_seconds?: int (60..86400, default 600), guard?: {max_error_rate?, max_p95_ms?, min_requests?}}`.
`GET /deployments/{id}/rollouts` -> `{items: Rollout[]}`. Actions `POST /rollouts/{id}/{pause|resume|advance|rollback}` -> Rollout.

Async: `POST /deployments/{slug}/predict-async` `{rows | columns+values, callback_url?}` -> 202
`{id, status: "queued", status_url, callback_secret: string|null}`.
`GET /async-predictions/{id}` -> `{id, deployment_id, status: "queued"|"running"|"succeeded"|"failed"|"expired", n_rows,
created_at, started_at, finished_at, expires_at, callback_url, callback_status: null|"delivered"|"failed",
result: {predictions, model, latency_ms, request_id}|null, error: {code, message}|null}`.
`GET /deployments/{id}/async-predictions` -> `{items: (same without result)[]}`.

StreamConsumer:
```
{id, deployment_id, name, kind: "platform"|"redis_streams"|"kafka", input, output: string|null, group,
 start: "latest"|"earliest", max_batch, max_per_second, hosts: string|null, has_secret: bool, enabled,
 state: "stopped"|"running"|"error", processed_messages, processed_rows, error_count, last_error: string|null,
 last_message_at, created_at}
```
`GET /deployments/{id}/stream-consumers` -> `{items, limits: {max_stream_consumers: int|null, consumers: int},
platform_available: bool, kafka_available: bool}`. Create body `{name, kind, input, output?, group?, start?, max_batch?,
max_per_second?, url? (redis URL or kafka bootstrap servers), username?, password?, security_protocol?}`.
PATCH: `name, output, max_batch, max_per_second, enabled`.

LoadTestReport: `POST /deployments/{id}/load-test {requests, concurrency, rows?}` ->
`{requests, ok, errors, concurrency, duration_ms, rps, latency_ms: {min, mean, p50, p95, p99, max},
backend: "in_process"|"dedicated", error_samples: string[], at}`.

Webhooks: `deployment.slo_breached`, `deployment.slo_recovered`, `deployment.rollout_started`,
`deployment.rollout_completed`, `deployment.rollout_rolled_back`, `async_prediction.finished`.
