# `services/deployment-runtime` — inference server for deployed pipelines

**Status:** implemented inside the server package, not in this directory.

The standalone serving runtime lives in
`services/api/pycaret_server/serving_runtime/` and ships in the same image as the
API (one artifact to build and patch). Start it with:

```bash
PYCARET_SERVING_RUNTIME_TOKEN=... pycaret-server serving-runtime --pool --port 8040
#   --runtime-id <id>   serve the deployments assigned to one runtime (read from the DB)
#   --manifest m.json   serve a fixed list of models (no DB needed)
#   --pool              serve whichever model the API gateway sends (path per request)
```

Contract (all but the probes need `Authorization: Bearer <token>`):

- `GET /healthz` (process alive), `GET /readyz` (every expected model loaded, else 503)
- `GET /metrics` (Prometheus text: requests, errors, latency histogram, batch sizes,
  models loaded)
- `GET /v1/models`, `POST /v1/models/{key}/load`, `DELETE /v1/models/{key}`
- `POST /v1/predict` `{model, path, rows, batching?}` (what the API gateway calls)
- `POST /v1/models/{key}/predict` `{rows}` (direct calls inside the network; logged
  to the monitoring store with `--log-predictions`)

The API keeps answering in-process by default; a deployment is moved to a runtime
with `PUT /api/v1/deployments/{id}/serving`. Rollouts, SLOs, async and streaming
inference are in `pycaret_server/serving_ops/`. Kubernetes objects come from the Helm
chart (`serving.groups`) or `GET /api/v1/serving-runtimes/{id}/manifests`.

Model loading goes through `serving_runtime.models.register_loader(flavor, loader)`:
a loader returns an object with `predict_rows(rows) -> list[dict]` and
`input_columns() -> list[str] | None`. The default flavor `pipeline` wraps the
server's own pipeline loader; other packagings (for example a generic python-function
wrapper) register their own flavor.
