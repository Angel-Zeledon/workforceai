# mlflow-es — Python SDK for the mymlflow.com platform

Drive [mymlflow.com](https://app.mymlflow.com) (hosted or self-hosted) from code:
upload data, train and compare models, register and deploy the winner,
predict, and read drift, without opening the web app.

- Distribution `mlflow-es`, import `mlflow_es`. It is **not** the open-source
  `mlflow` package, and both can be installed side by side.
- One runtime dependency: `httpx`.
- Python 3.11+.

## Install

```bash
pip install mlflow-es
# from a checkout of this repo, before it is on PyPI:
pip install ./packages/sdk-python
```

## Authenticate

Create an API key in the app under **Settings > API keys** (`pck_...`). It is
shown once. Scopes: `read` (list and inspect), `predict` (inference only),
`write` (implies read + predict), `admin` (superusers only, for `/admin/*`);
no scopes means read + write + predict. Keys can list and revoke keys but
not mint them: `client.auth.create_api_key` needs a session
(`Client.login`).

The REST reference is served by your server at `/api/docs` (OpenAPI at
`/api/v1/openapi.json`).

```python
from mlflow_es import Client

client = Client(api_key="pck_...")                          # https://app.mymlflow.com
client = Client("https://mlflow.example.com", api_key="pck_...")  # self-hosted
client = Client.from_env()       # MLFLOW_ES_URL, MLFLOW_ES_API_KEY (or MLFLOW_ES_TOKEN)
client = Client.login("me@example.com", "password")         # short-lived session token
```

| Setting | Argument | Environment | Default |
|---|---|---|---|
| Server | `base_url` | `MLFLOW_ES_URL` | `https://app.mymlflow.com` |
| API key | `api_key` | `MLFLOW_ES_API_KEY` | none |
| Session token (JWT) | `token` | `MLFLOW_ES_TOKEN` | none |
| API prefix | `api_prefix` | `MLFLOW_ES_API_PREFIX` | `/api/v1` |
| Key header | `api_key_header` | `MLFLOW_ES_API_KEY_HEADER` | `X-API-Key` (`X-PyCaret-Key` for older servers; `Authorization` sends the key as `Bearer`) |
| Timeout (s) | `timeout` | | `30` (uploads and profiles: `300`) |
| Retries | `max_retries` | | `3` |

## Quickstart: CSV to live endpoint

```python
from mlflow_es import Client

with Client.from_env() as client:
    ws = client.workspaces.list()[0]
    project = client.projects.create(ws.id, "Churn")

    ds = client.datasets.upload(ws.id, "churn.csv")           # or a DataFrame, bytes, a URL
    profile = client.datasets.profile(ds.id, target_column="churned")
    print(profile.suggested_task, profile.warnings)

    run = client.train(
        project.id, ds.id, target="churned",
        task="classification",
        models=["lr", "rf", "lightgbm"],      # omit to compare the default set
        fold_strategy="stratifiedkfold", fold=5, session_id=42,
        wait=True,                             # polls with backoff; raises RunFailedError
    )
    for trial in client.runs.leaderboard(run.id):
        print(trial.rank, trial.model_id, trial.metrics.get("AUC"))

    best = client.runs.best_trial(run.id)
    model = client.models.register(run.id, best.id, name="churn")   # new version each time
    dep = client.deployments.create(model.pipeline_id, "churn-v1")

    pred = client.deployments.predict(dep.endpoint_slug, {"tenure": 3, "plan": "basic"})
    print(pred.values)          # one value per row; pred.predictions has the full objects
    print(client.deployments.predict(dep.endpoint_slug, [{"tenure": 1}, {"tenure": 40}]).values)
```

## More

```python
# Full control over the experiment and run
exp = client.experiments.create(project.id, "baseline", task="regression", target="price",
                                data_source_id=ds.id, setup_params={"train_size": 0.8})
run = client.runs.create(exp.id, plan="compare", data_source_id=ds.id,
                         plan_params={"include": ["lr", "ridge"], "sort": "R2"})
run = client.runs.wait(run.id, timeout=1800, on_poll=lambda r: print(r.status))

# Artifacts (joblib pickle; only unpickle files from a server you trust).
# With a path the file is streamed to disk, never held in memory.
client.runs.download_trial(run.id, best.id, "model.pkl")

# Batch scoring
job = client.deployments.batch_predict("churn-v1", "to_score.csv")
job = client.deployments.wait_batch(job.id)
client.deployments.download_batch(job.id, "scored.csv")

# Monitoring
report = client.drift.latest(dep.id)        # DriftReport or None
metrics = client.deployments.metrics(dep.id)

# Anything not wrapped yet: same auth, retries and errors
client.request("GET", f"/deployments/{dep.id}/prediction-logs")
```

`workspaces`, `projects`, `datasets`, `experiments` and `runs` also have
`.iter(...)` (e.g. `client.datasets.iter(ws.id, page_size=100)`), which follows
cursors once the server pages results; every list method already accepts paged
responses. Every model keeps the
full server payload in `.raw` (`.to_dict()`).

## Errors and retries

All exceptions derive from `mlflow_es.MlflowEsError`:

| Exception | When |
|---|---|
| `AuthenticationError` | 401: missing, invalid, expired or revoked credential |
| `PermissionDeniedError` | 403: role, read-only key, or usage limit |
| `NotFoundError` / `ConflictError` / `BadRequestError` | 404 / 409 / 400 and 422 |
| `RateLimitError` | 429 still failing after retries (`.retry_after`) |
| `ServerError` | 5xx still failing after retries |
| `APIConnectionError`, `APITimeoutError` | no response |
| `RunFailedError` | `runs.wait` saw `failed` / `cancelled` (`.run`) |
| `WaitTimeoutError` | a wait helper gave up (`.last`) |

`APIError` carries `.status_code`, `.detail` and `.request_id`.

Retries use exponential backoff with jitter and honour `Retry-After`. 429 and
503 are retried for every method; 500 / 502 / 504 and read timeouts only for
GET / PUT / DELETE and for the two POSTs the SDK sends with an
`Idempotency-Key`: `runs.create` and `deployments.batch_predict`. The key is
one UUID per call, reused on every retry, so the server replays the first
result instead of starting a second run (a `409` "same key in progress" is
retried too). Pass `idempotency_key=` yourself to make a scheduled job safe
to re-run within 24 h. Other POSTs (register, deploy, upload) are never
resent after a 5xx.

API keys are rate limited per key (600 requests per minute by default).
`client.rate_limit` holds the last `X-RateLimit-*` values:
`{"limit": 600, "remaining": 598, "reset": 41.0}`.

## Testing your code

Pass any `httpx.Client` as `http_client`, for example one backed by `respx`, or
a Starlette `TestClient` for a self-hosted app in process.

## Migrating from `pycaret_client`

`from pycaret_client import ControlPlane` still imports (with a
`DeprecationWarning`); `ControlPlane` is now `mlflow_es.Client`, and methods
return typed models instead of dicts (`.to_dict()` gives the old shape).

## Development

```bash
uv run --no-sync pytest packages/sdk-python/tests -q
```

`tests/test_integration_inprocess.py` runs the whole flow against the real
FastAPI app (skipped without `pycaret-server`).

## Reproducibility and cost

```python
# What a run trained on, and its environment as a lock file
prov = client.repro.get(run.id)                  # data hash, commit, environment, seeds, warnings
open("requirements.txt", "w").write(client.repro.environment(run.id))   # or format="conda"

# Run it again with the same inputs and compare the metrics
rep = client.repro.reproduce(run.id, rtol=1e-6)
rep = client.repro.wait(rep["id"])               # "reproduced" or "diverged" (see report["explanations"])

# Your own training code: log its provenance (git commit, packages, data hash) once per run
client.repro.log_current(run_id, data_path="train.csv")   # key scope `track` is enough

# Cost of your own compute (prices are yours; they start at zero)
client.costs.set_price(ws.id, "default", cpu_hour=0.04)
client.costs.run(run.id)["cost"]
client.costs.summary(ws.id, group_by="project")["items"]
client.costs.create_budget(ws.id, "Team", 500, block_new_jobs=True)
```

