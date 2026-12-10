# Production smoke test - https://mlflow.es (2026-11-15)

Deployed commit (server `/opt/mlflow-es/DEPLOYED_COMMIT`): e47b9cc1. Images `pycaret-api:studio-v2`, `pycaret-web:studio-v2`.
Method: public API only (`/api/v1`), bearer token. Server access read-only (ps/logs/exec ls).

## Results

| # | Step | Status | Time | Notes |
|---|------|--------|------|-------|
| 1 | `POST /auth/login` | PASS | 1.3 s | Bearer token OK |
| 2 | `GET /workspaces`, create project | PASS | 0.1 s each | Workspace `mlflow.es`; project `Smoke test (automated, 2026-11-15)` id dbfeafed-064d-4db5-b0fb-0e920f3f4d37 |
| 3 | Dataset from sample (`blood`, 748 rows, binary) | PASS | 0.1 s | `POST /workspaces/{ws}/data-sources/from-sample` then `POST /data-sources/{id}/refresh` -> Dataset v1 (schema/dtypes profiled) |
| 4 | Pipeline spec (lr, dt, knn, fold=3) + execute | PASS (dispatch) | 0.6 s / 0.2 s | `POST /projects/{id}/pipeline-specs` 201, `POST /pipeline-specs/{id}/execute` 201, run 666bfcba-1b63-4f58-b789-0c48c05804db |
| 5 | Run completes, leaderboard CV-mean + baseline, artifact download | **FAIL** | run failed after 5 s | All 4 trials (lr, dt, knn, baseline) `failed`; leaderboard `[]`, no artifacts |
| 6 | Deployment / batch / plots / explain | NOT RUN | - | Blocked: no trial artifact exists |

Notes: engine itself works. Events show `experiment.fitted` and `model.created` for lr with CV metrics over 3 folds (Accuracy 0.7686, AUC 0.7589); the failure is only in persisting the model.
`POST /pipeline-specs/{id}/validate` returned 422 because I omitted the `available_columns` body: test error, not an app bug.

## Failure and root cause

Every trial fails in `execute_trial_job` with:
`PermissionError: [Errno 13] Permission denied: '/data/artifacts/runs'`
(trace: `runs/orchestrator.py:1176` -> `_save_trial_artifact` `orchestrator.py:751` -> `storage/local_fs.py:62` `p.parent.mkdir`).

Cause: in both api and worker containers, `/data/artifacts` is the named-volume mount (`compose.yml:60,75`, `artifacts:/data/artifacts`) and is owned by `root:root` (`drwxr-xr-x root root`), while the processes run as `pycaret` (uid 10001, `USER pycaret`). `/data` is `pycaret`-owned, `/data/artifacts` is not.
`infra/docker/Dockerfile.api:81` only does `mkdir -p /data && chown -R pycaret:pycaret /data`; it never creates `/data/artifacts`. Docker therefore creates the mountpoint as root, and the fresh named volume does not inherit pycaret ownership.

Suggested fix (do not apply by hand on prod):
- `infra/docker/Dockerfile.api:81` -> `mkdir -p /data/artifacts && chown -R pycaret:pycaret /data`. A named volume created after the rebuild inherits that ownership.
- The existing `artifacts` volume is already initialised as root, so it also needs a one-off `chown -R 10001:10001 /data/artifacts` (for example `docker run --rm -v mlflow-es_artifacts:/d alpine chown -R 10001:10001 /d`), or recreate the volume (it is empty).
- Alternative: mount the volume at `/data` instead of `/data/artifacts`. That would also let `/data/.secrets` persist.

## Secondary issue: worker reports unhealthy

`mlflow-es-worker-1` is `Up (unhealthy)`. The deployed `/opt/mlflow-es/compose.yml` has no `healthcheck` for `worker`, so it inherits the image `HEALTHCHECK` (`Dockerfile.api:100-102`), which probes `http://127.0.0.1:8020/readyz`. The worker runs no HTTP server, so the result is `Connection refused`.
Fix: copy the `worker` healthcheck from `infra/docker/docker-compose.prod.yml:218-222` (Redis PING plus `SELECT 1`) into the deployed compose, or set `healthcheck: {disable: true}`.

## Minor observations
- Worker log: `UserWarning: Could not attach a FileHandler to the logger at path logs.log` (engine logging, cwd not writable). Harmless but noisy (`packages/engine/pycaret/internal/logging.py:152`).
- Failed trials/runs report `error: null` at run level; the reason only appears per trial (`/runs/{id}/trials[].error`). Consider surfacing the first trial error on the run.

## Left in place
Project, data source `smoke-blood`, dataset, pipeline spec `smoke-classification`, and the failed run. Re-run steps 4-6 after the volume permission fix; the same spec can be executed again.

---

# Re-run after the artifacts-volume chown (steps 4-6)

Same spec `smoke-classification` executed again; run 879da6c9-ce86-442d-9ff5-45bf6eda905d.

| # | Step | Status | Time | Notes |
|---|------|--------|------|-------|
| 4 | Execute spec (lr, dt, knn, fold=3) | PASS | 0.2 s dispatch | 201 |
| 5 | Run completes | PASS | succeeded in ~5 s | 4/4 trials succeeded, no errors |
| 5 | Leaderboard | PASS | - | CV-mean metrics (Accuracy, AUC, Recall, Prec., F1, Kappa, MCC); lr best (Acc 0.7686, AUC 0.7589); `dummy` row flagged `Baseline: true` (Acc 0.7629, AUC 0.5) |
| 5 | Trial artifact download | PASS | 0.1 s | `GET .../trials/{id}/download` -> 200, `lr.pkl` (1005 B); `export/python_script` 200 (4.9 KB) |
| 6 | Promote best trial + create deployment | PASS | 0.1 s each | pipeline 345319b0..., deployment `smoke-blood-lr` active |
| 6 | Single prediction | PASS | 2.9 ms server latency | 2 rows -> classes 1 and 0 with probabilities |
| 6 | Batch prediction (2-row CSV) | PASS | queued -> succeeded in <5 s | output CSV downloaded with prediction + probability columns |
| 6 | Plots | PASS | 0.5 s | `confusion_matrix`, `roc_curve`, `feature_importance` answer 200; `/plots/registry` 200. Trial-level `/predict` 200 |

Test-side mistakes, not app bugs: first tries at plot kinds `auc` and `feature` returned 400 "Unknown plot kind"; the registry names are `roc_curve` / `feature_importance`.

Left in place: project, data source, dataset, spec, failed run 666bfcba (first attempt), successful run 879da6c9, promoted pipeline and active deployment `smoke-blood-lr`.
Server `ps` after the fix: api, postgres, redis, web healthy; worker healthy (recreated 2 min earlier). Both issues from the first report are resolved.
