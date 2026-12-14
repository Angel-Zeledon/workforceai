# mlflow-es — Python SDK for the mymlflow.com platform

Drive [mymlflow.com](https://labs.mymlflow.com) (hosted or self-hosted) from code:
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

client = Client(api_key="pck_...")                          # https://labs.mymlflow.com
client = Client("https://mlflow.example.com", api_key="pck_...")  # self-hosted
client = Client.from_env()       # MLFLOW_ES_URL, MLFLOW_ES_API_KEY (or MLFLOW_ES_TOKEN)
client = Client.login("me@example.com", "password")         # short-lived session token
```

| Setting | Argument | Environment | Default |
|---|---|---|---|
| Server | `base_url` | `MLFLOW_ES_URL` | `https://labs.mymlflow.com` |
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

## Training from code

Run your own training script on the workspace's compute agents (GPUs, several
machines with `torchrun`), log from inside it, and get a model package back.

```python
bundle = client.training_jobs.upload_code(ws.id, "./my-trainer")   # folder -> zip
env = client.training_environments.create(ws.id, "torch", kind="pip", spec="torch==2.5.1")
job = client.training_jobs.create(
    ws.id, project_id=project.id, name="resnet", command="python train.py",
    bundle_id=bundle["id"], environment_id=env.id,
    inputs=[{"name": "train", "kind": "dataset", "id": ds.id}],
    hyperparameters={"lr": 0.001}, resources={"gpu_count": 1}, register="resnet",
)
for line in client.training_jobs.follow_logs(job.id):
    print(line["text"])
job = client.training_jobs.wait(job.id)
pkg = client.model_packages.get(job.package_id)
client.model_packages.serve(pkg.id, gpu=True)
```

On a managed compute pool (Kubernetes nodes that scale to zero, spot, checkpoints):

```python
ov = client.compute.overview(ws.id)                       # clusters, pools, caps
pool = client.compute.create_pool(ws.id, ov["clusters"][0]["id"], "gpu-spot",
                                  gpu_count=1, spot=True, spot_provider="gke", min_nodes=0)
job = client.training_jobs.create(
    ws.id, project_id=project.id, name="resnet", command="python train.py", bundle_id=bundle["id"],
    compute={"pool_id": pool["id"], "spot": "prefer", "checkpoint": {"enabled": True}},
)
client.compute.set_quota(project.id, priority="high", max_gpus=2, trial_cpu=4)
print(client.compute.usage(ws.id)["projects"])
```

The code saves checkpoints in `$MLFLOW_CHECKPOINT_DIR`; after a preemption the next attempt
finds them there and gets `MLFLOW_RESUME=1`.

Inside the job (`train.py`):

```python
from mlflow_es.packages import save_package, infer_signature
from mlflow_es.tracking import JobRun
import os

run = JobRun.from_env()            # rank 0 logs; other ranks are no-ops
run.log_metric("loss", 0.42, step=1)
save_package(os.environ["MLFLOW_OUTPUT_DIR"], flavor="pytorch", model=net,
             torchscript=True, signature=infer_signature(x_example, y_example))
```

`mlflow_es.packages` imports no ML framework at import time; each flavor
(sklearn, xgboost, lightgbm, catboost, pytorch, tensorflow, transformers,
onnx, python_function) imports its library only when you save that flavor.
`client.model_packages.import_file(ws.id, "model.joblib", name=..., flavor="sklearn")`
imports a model trained elsewhere.

## Tracking

Log runs from your own training code. Experiments live in a project; the
fluent API keeps the active run for you and sends metrics in the background
(every 2 s or 500 points, and when the run ends).

```python
import mlflow_es.tracking as tracking

tracking.set_experiment("churn", project_id="prj_...")   # or $MLFLOW_ES_PROJECT_ID

with tracking.start_run("baseline", tags={"team": "growth"}) as run:
    tracking.log_params({"depth": 6, "lr": 0.1})
    for epoch in range(20):
        tracking.log_metrics({"loss": 1 / (epoch + 1)}, step=epoch)
    tracking.log_artifact("report.html", artifact_path="reports")
    tracking.log_confusion_matrix(["no", "yes"], [[90, 10], [8, 92]], "validation")
    tracking.log_model(model, "churn-model", sample_input=X_train)  # signature inferred
```

* The default client reads `MLFLOW_ES_URL` and `MLFLOW_ES_API_KEY`
  (`tracking.set_client(client)` to use another).
* Leaving the `with` block by an exception ends the run as `failed`;
  `KeyboardInterrupt` ends it as `cancelled`. If metric uploads failed,
  `end_run()` raises `TrackingFlushError` after finishing the run (the failures
  are also logged through `logging`).
* `start_run(nested=True)` makes a child of the active run. The active run
  belongs to its thread.
* `tracking.enable_system_metrics_logging(interval=10)` samples CPU, memory,
  disk, network and per-GPU load as `system/...` metrics. `pip install
  "mlflow-es[system]"` adds psutil; without it Linux `/proc` is used. GPUs come
  from `nvidia-smi` when it is present.

Search runs with a filter (a generator that follows pages):

```python
for r in tracking.search_runs(filter="metrics.auc > 0.9 AND params.depth = '6'",
                              order_by=["metrics.auc DESC"], max_results=20):
    print(r["name"], r["metrics"]["auc"])
```

Autologging patches the training libraries you already use; nothing is imported
unless it is installed, and a logging failure never interrupts training:

```python
tracking.autolog()                      # scikit-learn, xgboost, lightgbm, catboost,
                                        # lightning, keras, transformers, statsmodels,
                                        # raw PyTorch loops, Spark ML
tracking.autolog(["sklearn"], log_models=False, log_input_examples=True)
tracking.autolog(disable=True)          # restore every original function
```

With no active run, autologging starts one for each `fit` and ends it after.
Pipelines and searches create one run; `GridSearchCV` also logs up to 50
candidate child runs.

| Library | What is logged |
|---|---|
| statsmodels | fit options, `aic`/`bic`/`llf`/`rsquared`/`nobs`..., `coefficients.json` (params, bse, tvalues, pvalues), the results object |
| raw PyTorch (`"torch"`) | optimizer class and hyperparameters, parameter count, `train_loss`, `lr` and `grad_norm` every N optimizer steps (`log_every_n_steps`, default 50) |
| Spark ML (`"pyspark"`) | estimator params, stage names, the fitted model (`spark-model/`), `eval_<metric>` from an `Evaluator` inside a run |
| xgboost, lightgbm, catboost | also `feature_importance.json` |

A plain PyTorch loop has no `fit`, so autologging hooks torch's own optimizer-step
hook and `autograd.backward`; it opens a run named `torch-training` when none is
active. Inside Lightning, Keras or Transformers fits it stays quiet.

Everything is also on `client.tracking` with explicit ids:

```python
from mlflow_es import Client

t = Client().tracking
exp = t.get_or_create_experiment("prj_...", "churn")
run = t.create_run(exp["id"], name="by hand")
t.log_batch(run["id"], params={"a": 1}, metrics=[{"key": "m", "value": 1.0, "step": 0}])
t.log_artifacts(run["id"], "outputs/")              # walks the folder
t.download_artifacts(run["id"], "outputs", "./dl")  # presigned URL when the store signs
m = t.log_model(model, "churn-model", run_id=run["id"])
t.register_model(m["id"], "churn")
t.finish_run(run["id"])
```

Large logs are split to the server limits (1000 metric points, 100 params and
100 tags per request). Models are stored with their library's own format when
it has one (xgboost JSON, lightgbm text, catboost `.cbm`, keras `.keras`, torch
`state_dict`, transformers `save_pretrained`, ONNX); other models use joblib or
pickle. The server stores those files and never loads them, so registry versions
made from logged models are not deployable (ONNX excepted).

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

## Pipelines (DAG workflows)

```python
from mlflow_es import Client
from mlflow_es.pipelines import Pipeline

p = Pipeline("churn-weekly", params={"min_auc": 0.8})
load = p.step("load", "data_load", data_source_id="DS")
p.step("train", "train", needs=[load], mode="automl", pipeline_spec_id="SPEC")

c = Client.from_env()
pipe = c.pipelines.apply("WORKSPACE_ID", p.to_dict())   # idempotent: a version only when the definition changed
run = c.pipelines.run(pipe["id"], {"min_auc": 0.85}, wait=True)   # raises PipelineRunFailedError with the failing step
```

Shell: `python -m mlflow_es.pipelines validate|apply|run --wait|export` with `PYCARET_URL` and `PYCARET_TOKEN`
(`run --wait` exits 1 on a failed run, 2 on timeout). Use it from CI (GitHub Actions / GitLab CI).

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


## Science tools

`client.science` runs the server's science tools (statistics, symbolic maths, numerics, units,
design of experiments, chemistry, signals, curve fitting, instrument files). Results are typed
(`ScienceResult`) and render in Jupyter (tables, numbers, MathML equations).

```python
c = Client.from_env()          # MLFLOW_ES_WORKSPACE_ID selects the workspace (or c.science.use(ws_id))
r = c.science.stats.ttest(data=df, sample="weight", group="arm")   # DataFrame, dict, rows or dataset id
r.scalars(); r.table(0); r.equations(); r.metrics; r.save_json("ttest.json")
c.science.cas.simplify("sin(x)^2 + cos(x)^2")
c.science.run("numeric.ode_ivp", {"rhs": "-k*y", "y0": 1}, k=0.3)    # any tool id; kwargs merge into params
c.science.labio.parse_jcamp("spectrum.jdx")                        # file read locally, max 8 MB

c.science.tools("stats")                 # catalog; c.science.describe("stats.ttest") shows every parameter
c.science.stats.load().anova_oneway      # attach every catalog tool as a documented method
sw = c.science.sweep("numeric.ode_ivp", base, {"k": [0.1, 0.2], "T": (1, 10, 5)},
                     output_metric="y_end", wait=True)
sw.to_dataframe()

rep = c.science.create_report("Kinetics", ["Intro text", r])       # strings, results, block dicts
c.science.export_report(rep["id"], "tex")                          # md | tex | html
c.science.track(r.id, project="PROJECT_ID")                        # save as a tracking run
```

Errors keep the server's code: `except ScienceError as e: e.code, e.params` (for example
`science_cap_reached` with `params["limit"]`). The Spanish message is `e.params["detail_es"]`.
