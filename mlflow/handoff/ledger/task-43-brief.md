# Task 43: External deployments + monitoring SDK (API + Python SDK)

Owner (2026-11-11): models deployed on the customer's own platform must still
be monitored from PyCaret Studio (drift, alerts, retraining decisions).

## Do
1. **External deployment registration** (API): `POST
   /workspaces/{ws}/external-deployments` {name, trial_id, platform
   (docker|aws-ecs|aws-sagemaker|azure-containerapps|gcp-cloudrun|kubernetes|other),
   url?} → creates an `ExternalDeployment` row linked to the trial and its
   input schema, and issues a **scoped ingestion key** (shown once; stored
   hashed; scope = this external deployment only; revocable/rotatable).
   List/get/delete/rotate-key routes with workspace checks. Alembic migration
   (unique random revision id chained off the single head in your base).
2. **Ingestion endpoint**: `POST /external-deployments/{id}/predictions`
   authenticated ONLY by that key (header `X-PyCaret-Monitor-Key`), body =
   batch of up to 1 000 records {features, prediction, probabilities?,
   actual?, timestamp?, request_id?}; validates columns against the schema
   (rejects with per-record errors, accepts the valid ones); stores into the
   SAME prediction-log storage the in-house deployments use (find it:
   prediction_logs / monitoring / drift code) so existing drift and
   monitoring screens work for external deployments too; `POST
   /external-deployments/{id}/actuals` to attach ground truth later by
   request_id. Rate-limit per key (simple in-process token bucket, settings).
3. **Python SDK** in `packages/sdk-python/` (currently a README stub): package
   `pycaret-monitor` (import `pycaret_monitor`), dependency-light (httpx only),
   `Monitor(url, key, batch_size=100, flush_interval=5.0)` with
   `log(features: dict | DataFrame row, prediction, probabilities=None,
   request_id=None)`, `log_actual(request_id, actual)`, background thread
   batching, bounded queue (drop oldest + warn on overflow), retries with
   backoff, never raises into the caller's predict path, `close()`/context
   manager/atexit flush. Hatchling pyproject; add it to the uv workspace;
   tests with respx.
4. Wire the Task 42 serving app's optional hook to use this SDK when
   `PYCARET_MONITOR_URL`/`PYCARET_MONITOR_KEY` are set (if Task 42's code
   isn't in your base, expose a tiny stable function the kit can call and
   document it; the controller integrates).
5. Tests: key scope (a key can't post to another deployment), revoked key
   401, schema validation partial accept, logs visible through the existing
   monitoring/drift read APIs, actuals attach, rate limit, SDK batching /
   overflow / retry / never-raise.
6. Release-notes text in the report; ADR text for the new package.
