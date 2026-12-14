# WAVE12-SERVING report

- Branch: `feat/studio-v2-serving` (worktree `.worktrees/sv2-serving`), base int20 `dc771df7`
- Commit: `c2b9f855` (single WIP commit, not pushed). The worktree is clean.
- Design note: `design-serving.md` (done earlier)
- Status: implementation complete, tests written but **not run**. The run was cut short by the coordinator's wrap-up request.

## DONE

**Backend (`services/api/pycaret_server/`)**
- `serving_runtime/`: a standalone runtime process (`pycaret-server serving-runtime` / `python -m pycaret_server.serving_runtime`).
  - Three sources: `--manifest`, `--runtime-id` (DB, refreshed) and `--pool`.
  - Bearer token from the env only; it refuses to start without one.
  - `/healthz`, `/readyz`, `/metrics` (Prometheus text, no client library), `/v1/predict` (gateway), `/v1/models/{key}/predict|load`, DELETE unload.
  - Dynamic batching, LRU multi-model store with `register_loader` flavors.
  - Log sink to PredictionLog (source `runtime`).
- `serving_ops/gateway.py`: per-deployment routing (in_process default | dedicated).
  - Falls back to in-process if fallback is on.
  - Otherwise 503 `serving_runtime_unavailable`, 504 `serving_runtime_timeout`; coded 422 errors pass through.
  - Runtime failures are logged as error rows so SLOs and guards see them.
  - Challengers and shadows are mirrored to the runtime.
- `serving_ops/slo.py`: p95 / error-rate SLOs per window, evaluated in a scheduler tick.
  - MetricPoint `slo_breach` plus webhooks `deployment.slo_breached` / `slo_recovered`.
- `serving_ops/rollouts.py`: rollout strategies that extend challengers instead of duplicating them.
  - Canary steps with automatic rollback on the error-rate / p95 guard.
  - Blue/green switch, then verification with an automatic restore of the former champion.
  - Pause / resume / advance / rollback, plus webhooks.
- `serving_ops/async_predict.py`: async inference over the job queue or in-process.
  - Callback signed with HMAC (`X-Mymlflow-Signature`) and sent through the egress guard.
  - Expiry; requeue of stale jobs.
- `serving_ops/streams/`: stream consumers.
  - Redis Streams (XREADGROUP / XACK) and Kafka (confluent-kafka, optional extra, manual commit).
  - Broker host SSRF checks plus `PYCARET_STREAM_ALLOWED_HOSTS`.
  - Consumers run under a supervisor with DB leases, either in the API or as `pycaret-server stream-consumers`.
- `serving_ops/loadtest.py`: p50/p95/p99 load tests, via the API route and the `pycaret-server load-test` CLI.
- `serving_ops/manifests.py`: Kubernetes manifests (Deployment / Service / HPA cpu|rps|latency, KEDA scale-to-zero, GPU) and compose.
- `serving_ops/tick.py`: APScheduler job `serving_tick`.
- `api/serving.py`: all routes (runtimes CRUD and health/start/stop/manifests, multi-model predict, deployment serving config, rollouts, async, stream consumers, load test).
- Also changed: `app.py`, `openapi.py`, `worker.py`, `demo.py` (13 restricted routes), `billing.py` (usage keys), `cli.py`, `config.py`, `challengers.py`, `api/deployments.py`, `api/webhooks.py` (6 new events).
- Migration `20261209_1200_b8d2f4a6c1e3_model_serving.py`: down_revision `f1a3c5e7b9d2`, single head, reversible.
- 47 new error codes with en+es strings in `errors.json`.

**Infra**
- Helm: `values.yaml` `serving:` (groups, autoscaling, scaleToZero, gpu, streams) and `templates/serving-runtime.yaml`; serving env in `api-deployment.yaml`.
- `docker-compose.prod.yml`: `serving` (profile serving, `deploy.replicas`) and `streams` services.
- `services/deployment-runtime/README.md`.

**UI / docs / SDK / MCP** (done by forks, committed here)
- Serving tab on the deployment, ServingRuntimes page, cards (runtime, batching, SLO, rollout, async, streams, load test), i18n en+es, help tips.
- Five docs pages in en and es, plus nav.
- SDK `client.serving` and `verify_callback_signature`.
- MCP tools `get_serving_status`, `list_stream_consumers`, `get_async_prediction`.

**Tests written (not run)**
- `services/api/tests/test_serving_unit.py`: metrics, batcher, model store, runtime app, SLO math, rollout validators, stream parsing and sources, Kafka with a fake client, hosts, manifests, load test, signature.
- `services/api/tests/test_serving_runtime_process.py`: a real subprocess with a tiny sklearn model. Covers probes, auth, predict parity with the in-process path, batching under concurrency, coded 422, metrics, and the gateway `ServingTarget` against the process.
- `services/api/tests/test_serving_api.py`: runtimes CRUD and roles, evaluation caps, gateway with a MockTransport runtime (fallback / 503 / 504 / 422), multi-model endpoint, SLO breach and recovery, canary, auto rollback (errors and latency), blue/green restore, async (poll, failure, caps, signed callback, expiry), streams API, ConsumerRunner, supervisor leases, load test, tick, webhooks and demo, openapi.
- Static checks passed: ast.parse on all 46 changed .py files, json.load on all 40 locale files, no CRLF, no control characters.

## NOT DONE

- **Tests not executed** (no VPS run, per the override). Expect a first round of fixes. The tests were written against the code, but several assumptions in `test_serving_api.py` were not checked line by line:
  - Response shapes (`listing["limits"]`, `launcher`, `serving_status` keys, rollout `history` event names, `last_check`).
  - `World` role names (`wsviewer`, `outsider`).
  - The billing route path `/workspaces/{ws}/billing`.
  - `model_approvals.is_required` as the monkeypatch target.
  - `account_limits.check_endpoint_predictions` signature in the stream cap test.
  - `demo.route_restriction`.
  - `StreamConsumer` / `AsyncPrediction` constructor fields.
  - The openapi path.
- No migration test was written (planned: upgrade / downgrade / upgrade on a temp SQLite, single-head check).
- `uv.lock` not regenerated for the new `kafka` extra; CI's `uv sync` re-locks.
- `docs/revamp/DECISIONS.md` not updated (off-limits).
- Docs wording mismatch to fix: the self-hosting docs say the process launcher "restarts runtimes after its own restart". The code actually starts them on demand at the first request.
- Not verified: whether monitoring alert rules accept the metric `slo_breach`. A grep found no metric whitelist, so it is probably free-form.

## Dependencies

| Dependency | Version | License | How |
|---|---|---|---|
| confluent-kafka | >=2.3 (checked 2.16.2) | Apache-2.0 (librdkafka BSD-2-Clause) | optional extra `kafka` in `services/api/pyproject.toml`, lazy import |
| redis | existing | MIT | already a dependency |

No `mlflow` package was added and no third-party code or text was copied.

## Questions for the owner

1. Process launcher in single-node installs: start runtimes on demand (current behaviour) or at boot?
2. Evaluation caps: runtimes 1, replicas 1, stream consumers 2, plus the async-pending and load-test request caps. Are these values OK?
3. Rollouts are blocked when model approvals are required (`rollout_needs_approval_off`). Should we instead require approval of the challenger?
