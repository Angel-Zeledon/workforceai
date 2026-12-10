# Task 43 report: external deployments + pycaret-monitor SDK

Branch feat/studio-v2-t43 (base 5ccd07a9).

## Design choices
- Storage: each ExternalDeployment owns a hidden `Deployment` row (`status="external"`, slug `ext-<uuid>`, never served: predict returns 409). Records become `PredictionLog` rows (one per record, `request_sample=[features]`, `response_sample=[prediction]`) plus `requests` MetricPoints, so existing `/deployments/{id}/prediction-logs`, `/metrics`, `run_drift_check` and `/drift-reports` work with the registration's `deployment_id`. New nullable JSON `prediction_logs.meta` holds `{source, probabilities, actual}`.
- Key: `pcm_` + 32 random bytes, shown once, SHA-256 stored, `hmac.compare_digest`, scoped to one external id (path id + key hash), revoke = hash cleared (immediate), rotate = old key dead immediately. Always 401 for unknown id / bad / revoked key. Key never logged.
- Limits: 1000 records (413), body cap `PYCARET_MONITOR_INGEST_MAX_BODY_BYTES` (5 MB, 413), per-deployment token bucket `PYCARET_MONITOR_INGEST_RECORDS_PER_MINUTE` (12000, 429 + Retry-After). Duplicate `request_id` is ignored (idempotent retries). Strict column validation (missing and unexpected) when the trial dataset schema is available; skipped otherwise (`schema_validation=false`).
- Migration 3c8f1a9d27b4, down_revision e709b6490536 (controller re-chains).
- SDK lives at `packages/sdk-python/monitor/` (own pyproject, workspace member) because `packages/sdk-python` already holds the working `pycaret-client` package, which is untouched.

## PYCARET_MONITOR_URL
`https://<studio-host>/api/v1/external-deployments/<id>/predictions` (returned as `monitor_url` on register/get/list/rotate). Header `X-PyCaret-Monitor-Key`. Body `{"records":[{features, prediction, probabilities?, request_id?, timestamp?, actual?}]}`. Actuals: same base + `/actuals`. The SDK accepts either the predictions URL or the bare base.
Note: `monitor_url` is derived from the request host; behind a proxy that rewrites Host, users must correct it.

## Task 42 hook
Task 42 code not in base. Stable call for the kit: `from pycaret_monitor import from_env; monitor = from_env()` (None when env unset), then `if monitor: monitor.log(features, prediction, probabilities, request_id)`. Controller wires it in at integration.

## SDK usage
```python
from pycaret_monitor import Monitor

with Monitor("https://studio.example.com/api/v1/external-deployments/<id>/predictions", "pcm_...") as monitor:
    for row in incoming:                      # dict, Series or one-row DataFrame
        pred = model.predict(row)
        rid = monitor.log(row, pred, probabilities=None, request_id=row.get("order_id"))
    monitor.log_actual(rid, actual=1)         # ground truth arrives later
# close() flushes; also flushed at interpreter exit
```

## Release notes text
ADDED: External deployments. Register a model running on your own platform (Docker, AWS ECS/SageMaker, Azure Container Apps, Cloud Run, Kubernetes, other) and monitor it in Studio. Scoped ingestion key (shown once, hashed, rotatable/revocable), `POST /external-deployments/{id}/predictions|actuals`, rate limited. Records feed the existing monitoring and drift screens.
ADDED: `pycaret-monitor` Python SDK (httpx only): batching background thread, bounded queue, retries, never raises into the predict path.
CHANGED/INTERNAL: `prediction_logs.meta` column; migration 3c8f1a9d27b4.
TESTS: 14 API tests, 10 SDK tests.

## ADR text
Title: Add `pycaret-monitor` package (new workspace member, dep: httpx).
Context: customers deploy models outside Studio and still need drift/monitoring. Decision: a separate tiny PyPI package with only httpx as dependency so it installs inside any serving image without pulling the engine or server; talks to a scoped ingestion endpoint rather than a user API key. Alternatives rejected: reusing user API keys (over-privileged), shipping the logic inside `pycaret-client` (requests dependency, control-plane scope). Consequences: one more package to version/publish; httpx is already a server dependency.

## Fix report, round 1
Changes:
1. Audit/size: new pure-ASGI `IngestBodyLimitMiddleware` (`ingest_limit.py`, outermost) rejects oversize ingestion bodies with 413 before any auth/audit, via Content-Length and by capped buffering for chunked bodies; `AuditLogMiddleware` skips `/external-deployments/{id}/predictions|actuals`.
2. Hidden deployment: excluded from `list_deployments`; 404 on GET/DELETE/rollback by id, predict by slug and batch upload; `pipeline_id` is no longer set on the hidden row so pipeline deletion is not blocked. Monitoring/drift/log reads still work for it.
3. Non-finite: SDK maps NaN/Inf to null; server rejects only the offending record (features, prediction, probabilities, actual; actuals too).
4. Ingestion handlers are sync `def`; only an async dependency reads the body.
Minors: timestamp window (<= 5 min future, <= `PYCARET_MONITOR_INGEST_MAX_AGE_DAYS`=30 days old); `record_predict_metrics` moved to `monitoring/predict_metrics.py`; SDK close() capped (default 5 s), flush(timeout) honoured, log() after close returns None, atexit unregistered on close, lost-batch caveat documented; `PYCARET_PUBLIC_URL` used for `monitor_url`; `__all__` already sorted.
Commands/output: `pytest services/api/tests/test_external_deployments.py` -> 20 passed; `pytest test_session22.py test_batch_predictions.py` -> 25 passed; SDK `pytest packages/sdk-python/monitor/tests` -> 14 passed; `ruff check` + `ruff format --check` on touched files -> clean.
