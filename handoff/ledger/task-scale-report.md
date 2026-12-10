# WAVE13-SCALE: data at scale (partial: stopped by the WRAP UP order)

Branch `feat/studio-v2-scale` (worktree `.worktrees/sv2-scale`), from int20 `dc771df7`.
WIP commit: `e0a369d7`. The worktree is clean. Nothing was pushed and nothing ran on the VPS.
Design note: `design-scale.md` (in this folder). It holds the full plan, the API list and the data model.

**Status:** the backend core is written but not reachable over HTTP. It has had no tests and has never been run. The only checks so far are `ast.parse` and a scan for control characters, both on every changed file. There is no local pandas or pyarrow.

## DONE (committed in e0a369d7)

### Settings and limits

- `config.py` has a "Data at scale" block:
  - partition and chunk sizes;
  - the extraction safety cap (200M rows) and its timeout;
  - the memory budget and pandas overhead factor;
  - local cache size, DuckDB memory and threads;
  - AutoML sample sizes, full-fit epochs and validation rows;
  - Dask and Ray addresses;
  - batch partition size and cap, leases and attempts;
  - monitoring sample size, active-job cap and rate limits.
- `PlanLimits.max_scale_rows` (evaluation default 2M) and `max_scale_batch_rows` (evaluation default 1M).

### `scale/` package

- **`errors.py`**: `ScaleError(code, message, status, **params)`.
- **`memory.py`**: an Arrow-based memory estimate with a budget that respects cgroups. `admit()` refuses with a coded 413.
- **`store.py`**:
  - partitioned Parquet under `scale/<ws>/<id>/part-NNNNN.parquet` plus `_manifest.json`;
  - `PartitionWriter`, with a cap that either fails or truncates;
  - an LRU local cache for parts held on S3;
  - `iter_frames` and `read_frame`; `read_frame` is memory-guarded.
- **`profile.py`**: out-of-core column statistics that can be merged across parts:
  - count, missing, min/max, mean and standard deviation;
  - top values, a KMV distinct-count sketch, and histograms.
- **`sampling.py`**: seeded random, stratified (exact quotas with a per-class floor), time_recent and time_ordered sampling, plus `auto` to pick one.
- **`extract.py`**:
  - streamed extraction:
    - Postgres/Redshift through named cursors, MySQL through `SSCursor`;
    - SQL Server and Oracle through `fetchmany`;
    - Snowflake through `fetch_pandas_batches`, BigQuery through `to_arrow_iterable`;
    - CSV through pyarrow `open_csv`, Parquet through `iter_batches`;
  - everything runs under `sql_guard`, with a longer statement timeout for extraction;
  - push-down of projection, filters and group-by/aggregations. Column names are checked against the source, names are quoted per dialect, values become safe literals, and the query is validated again.
- **`spark.py`**:
  - a Spark Connect / Databricks driver: test, list, introspect, and a capped `read_full`;
  - streamed reads and `write_table`;
  - a session factory that tests can replace.
- **`driver.py`**: a `parquet_dataset` driver whose `read_full` refuses data larger than the memory budget.
- **`service.py`**:
  - materialize a source as a `scale_materialize` job (Redis or a local executor);
  - progress tracking, coded failures and clean-up of partial output;
  - activate the new copy on the source and prune old copies that nothing uses;
  - `register_as_source`, and the job handlers.
- **`training.py`**:
  - the full-data support map;
  - sample preparation, cached per dataset and per plan as a CSV upload of the workspace;
  - `full_fit`:
    - `partial_fit` (naive Bayes gets one pass);
    - XGBoost external memory through `DataIter`;
    - XGBoost or LightGBM over Dask;
    - keeps the preprocessing that was fitted during the search;
    - holds out a deterministic ~10 % validation slice and reports metrics on it.
- **`recipes.py`**:
  - data-prep recipes translated to DuckDB views over the Parquet parts, covering all 12 ops and formulas built from the recipe's own AST;
  - the result is streamed into a new dataset;
  - `start_prepare` and `run_prepare`.
- **`batch.py`**: partitioned batch scoring.
  - `BatchPrediction` with `input_format="scale_dataset"`, plus one `ScaleTask` per row slice;
  - claim and lease, lease expiry and requeue, resume;
  - backends: local or Redis jobs, Ray or Dask (pure bytes in, bytes out), or agents pulling the work;
  - per partition: decision rule (rank is within the partition), opt-out suppression, and the output part;
  - finalize:
    - registers the output dataset;
    - optionally writes a Spark table;
    - writes a merged download when the output is 1M rows or fewer;
    - runs monitoring on a capped sample.
- **`backends.py`**: the `ExecutionBackend` protocol (`check`, `describe`, `map`, `map_predict`) with Local, Queue, Ray and Dask implementations. This is the interface the HPO branch's `TrialLauncher` can use.

### Wiring

- **`sql_guard`**: a `spark` dialect:
  - backticks;
  - no `$` and no `{}`;
  - doubled quotes refused;
  - REFLECT, JAVA_METHOD, TRY_REFLECT, CACHE and MSCK forbidden;
  - LIMIT supported;
  - `session_guard_statements(dialect, timeout_s)`.
- **`factory`**: registers `parquet_dataset` and `spark`; `_REQUIRES` gains spark → pyspark.
- **`connections.py`**:
  - `spark` added to `SQL_SOURCE_KINDS`;
  - `parquet_dataset` cannot be chosen as a connection kind;
  - reads of `parquet_dataset` carry the workspace stamp.
- **`uploads.SERVER_ONLY_CONFIG_KEYS`** gains `scale_dataset_id`.
- **DB:** models `ScaleDataset` and `ScaleTask`. Migration `a7c3e9b1d5f2` follows `f1a3c5e7b9d2`; it is reversible and has a single head.
- **`dispatch_run`:** new field `RunCreate.sample`. A source with a ready large copy (or of kind `parquet_dataset`) trains on a sample, and `snapshot["scale"]` records how the sample was drawn.
- **Orchestrator:** a `full_fit` follow-on action that creates a new trial of kind `full_data`. `params._full_data` records the method, rows, validation rows and dropped rows.

## NOT DONE

1. **HTTP router** `api/scale.py` (tag `data-scale`), mounted in `app.py`, with the `openapi.py` tag description. It needs these routes:
   - `/workspaces/{ws}/scale/limits`;
   - `/data-sources/{id}/scale`, `.../scale/materialize`, `.../scale/pushdown-preview`;
   - `/scale-datasets/{id}` (GET and DELETE), `/profile`, `/sample-preview`, `/prepare`, `/register`;
   - `/runs/{id}/scale`, and `/runs/{id}/trials/{tid}/full-fit`, which reuses `_trial_access`, `_build_action_spec_from_trial`, `_check_action_quota` and `_submit_action` in `api/runs.py`;
   - `/deployments/{ref}/batch/partitioned`, `/batch-jobs/{id}/partitions`, `/batch-jobs/{id}/resume`.

   It also needs role checks (viewer, editor, demo blocked), rate limits (`rate_limit_scale_*`) and mapping of `ScaleError` to `ApiError`.
2. **Agent routes:**
   - `/agent/scale/claim`, `tasks/{id}/input`, `model`, `output` (PUT Parquet), and `finish`;
   - the agent client loop advertising `frameworks.scale_v1`;
   - `batch.requeue_expired` called from a periodic sweeper.
3. **Worker:** `worker.register_handler` for `scale_materialize`, `scale_prepare` and `scale_batch_partition`, each pointing to `scale.service.handle_job`.
4. **Plans:**
   - `LimitKey` and `LIMIT_LABELS` entries for `scale_rows` and `scale_batch_rows`;
   - count scale dataset bytes in `_stored_bytes`;
   - delete the Parquet parts when a workspace or data source is deleted.
5. **Error catalog:**
   - add `"ScaleError"` to HELPERS in `tests/_error_codes.py`;
   - add en and es strings in `apps/web/src/i18n/locales/{en,es}/errors.json` for every new code, `scale_*` and `spark_*` alike. Codes are listed in the `scale/` sources (grep `ScaleError(`).
6. **Dependencies:**
   - pyproject: `duckdb` as a core dependency (MIT);
   - extras `scale-distributed` (dask[distributed], BSD-3), `scale-ray` (ray, Apache-2.0) and `spark` (pyspark[connect], Apache-2.0);
   - a DECISIONS.md ADR;
   - `uv.lock` is not updated (offline; same precedent as dataval).
7. **Tests:**
   - store, profile and sampling, including a dataset larger than the cap at modest size (cap shrunk via env);
   - extract and push-down with a fake cursor;
   - DuckDB recipes (importorskip);
   - `partial_fit` full fit;
   - partitioned batch with resume and lease expiry;
   - Spark with a fake session;
   - backends;
   - the API and agent flow;
   - migration up and down.
8. **UI (en and es):**
   - DataProfile card showing size, partitions, memory estimate and a "Prepare for large data" button;
   - sampling preview;
   - run banner with "Refit on all rows" and leaderboard labels for full-data support;
   - partitioned batch mode with progress and resume;
   - Spark connection kind;
   - HelpTips; vitest tests.
9. **SDK methods** (`packages/sdk-python`), **MCP read tools**, **docs** (en and es), and the **release-notes entry**.
10. **Known gaps to review in the code:**
    - The training sample is drawn synchronously inside `dispatch_run`. It is cached per plan, but the first draw over a very large dataset blocks the request; it should move to a job.
    - `dedupe` on DuckDB does not guarantee which row is kept.
    - As-of joins: no `nearest` and no tolerance.
    - `control_pct` is not supported in partitioned batches.
    - Dask full-fit scatters the transformed partitions from the server, so the server's network bandwidth is the limit.

## New dependencies (planned, not yet in pyproject)

| Package | License | Version floor | Where |
|---|---|---|---|
| duckdb | MIT | >=1.1 | core (services/api) |
| dask[distributed] | BSD-3-Clause | >=2024.8 | extra `scale-distributed` |
| ray | Apache-2.0 | >=2.30 | extra `scale-ray` |
| pyspark[connect] | Apache-2.0 | >=3.5 | extra `spark` |

pyarrow (Apache-2.0) is already a core dependency. Polars is not used.

## Session 2026-12-09 (Mac)

Worktree `.worktrees/sv2-scale`, branch `feat/studio-v2-scale`, from `e0a369d7`. Small commits, nothing pushed. Only static checks were run (`ast.parse`, `json.load`, control bytes, conflict markers, alembic single head). No tests ran.

### Built this session

- **HTTP router** `api/scale.py` (tag `data-scale`, registered in `openapi.py`, mounted in `app.py`). Routes:
  - `/workspaces/{ws}/scale/limits`
  - `/data-sources/{id}/scale`, `.../scale/materialize`, `.../scale/pushdown-preview`
  - `/scale-datasets/{id}` (GET, DELETE), `/profile`, `/sample-preview`, `/prepare`, `/register`
  - `/runs/{id}/scale`, `/runs/{id}/trials/{tid}/full-fit` (reuses `_trial_access`, `_build_action_spec_from_trial`, `_check_action_quota`, `_submit_action`)
  - `/deployments/{ref}/batch/partitioned`, `/batch-jobs/{id}/partitions`, `/batch-jobs/{id}/resume`
- Reads need workspace membership; writes use `require_workspace_writer` (viewer and demo are refused). Expensive routes use `rate_limit_scale_user` / `rate_limit_scale_window_seconds`.
- `ScaleError` is turned into an `ApiError` by an app-wide handler (`request_errors.py`). `"ScaleError"` is in `tests/_error_codes.py` HELPERS.
- About 50 error codes have en and es strings in `errors.json`.
- **Plans:** `LimitKey` and `LIMIT_LABELS` gain `scale_rows` and `scale_batch_rows`. Scale dataset bytes count in `_dataset_bytes` (so in storage and usage). `scale.service.purge_source` / `purge_workspace` delete Parquet parts when a data source or workspace is deleted.
- **Worker:** handlers registered for `scale_materialize`, `scale_prepare` and `scale_batch_partition`.
- **Migration:** revision renamed from `a7c3e9b1d5f2` to `9c358a07e5db` (file `20261209_1300_9c358a07e5db_scale_datasets.py`). It was grepped across all `feat/studio-v2-*` branches and found nowhere else. `down_revision` is still `f1a3c5e7b9d2`. One head on this branch. **The integrator must re-chain it.**
- **Dependencies** (`services/api/pyproject.toml`, extras only, `uv.lock` updated with `uv lock`; the lock change is additions only):

  | Package | License | Floor | Locked | Extra |
  |---|---|---|---|---|
  | duckdb | MIT | >=1.1 | 2.0.1 | `scale` |
  | dask[distributed] | BSD-3-Clause | >=2024.8 | 2026.11.0 | `scale-distributed` |
  | ray | Apache-2.0 | >=2.30 | 2.61.0 | `scale-ray` |
  | pyspark[connect] | Apache-2.0 | >=3.5 | 4.3.0 | `spark` |

  Licenses were checked on PyPI metadata for those versions. The transitive packages of dask, ray and pyspark (py4j, tblib, toolz, zict, ...) were NOT audited one by one; the integrator should check them. pyarrow was already a core dependency.
  - Without duckdb, recipes answer a coded 501 `scale_backend_unavailable`. Ray and Dask import lazily and answer coded 501/422 errors when absent or not configured.
  - Decision for the owner: duckdb is an extra here (the design said core). To make it core, move it into `dependencies`.
- **UI** (en and es):
  - `LargeDataCard` on the data profile page (rows, partitions, size, memory estimate, on-cap choice, prepare, delete, sample preview).
  - `RunScaleBanner` on the run page ("Trained on N of M rows", "Refit on all rows").
  - `PartitionedBatchCard` on the deployment Test tab (progress bar, Resume).
  - `ScaleLimitsCard` on Usage & limits (caps and installed engines).
  - Strings are in `data.json` (`scale.*`), `deploy.json` (`scaleBatch.*`), `settings.json` (`scaleLimits.*`). 8 help entries (7 in `help/data.json`, 1 in `help/deploy.json`), all <= 320 chars.
  - There is no node_modules here, so typecheck and vitest were not run.
- **SDK:** `client.scale` (`packages/sdk-python/mlflow_es/resources.py`). **MCP:** read tool `describe_large_data` (scope `read`).
- **Docs:** `apps/site/content/docs/{en,es}/guides/data/large-data.mdx`, added to `lib/docs/nav.ts`. The es file has no `sourceHash`.
- **Tests written, not run:**
  - `services/api/tests/test_scale_core.py`: store, profile, sampling, push-down, spark dialect, memory guard, backends, missing duckdb, migration head and up/down.
  - `services/api/tests/test_scale_api.py`: HTTP flow with a CSV source (materialize, profile, sample, cap fail and truncate, partitioned batch, resume).
  - SDK and MCP tests (one each).
  - `apps/web/src/components/scale/scale.test.tsx`.
- Release notes: section `## scale` appended to `release-notes-int21.md`.

### Seam for the HPO branch (`scale/backends.py`)

`ExecutionBackend` protocol: `name`, `check()`, `describe()`, `map(fn, items) -> list` and `map_predict(model_blob, inputs) -> list`.
- `map` returns an exception object in place of a failed item; it does not raise. `fn` must be importable on remote workers.
- Implementations: `LocalBackend` (threads, `scale_local_parallelism`), `QueueBackend`, `RayBackend`, `DaskBackend`.
- `get_backend(name)` and `register_backend(name, backend)` are the lookup and extension points.
- HPO's `TrialLauncher` can wrap `get_backend(...).map(run_trial, trial_specs)`, or register its own backend with `register_backend`. HPO was not edited.

### New env vars

None new this session. The existing `PYCARET_SCALE_*` settings in `config.py` are documented in the guide. These are the ones to set: `SCALE_DASK_SCHEDULER`, `SCALE_RAY_ADDRESS`, `SCALE_MEMORY_BUDGET_BYTES`, `SCALE_EXTRACT_MAX_ROWS`, `RATE_LIMIT_SCALE_USER`, `RATE_LIMIT_SCALE_WINDOW_SECONDS`.

### NOT done

1. **Agent routes** `/agent/scale/*` (claim, input, model, output, finish), the agent client loop with `frameworks.scale_v1`, and a periodic `batch.requeue_expired` sweeper. Batch backend `agents` therefore has no consumer. Requeue only happens when `/batch-jobs/{id}/partitions` or resume is called.
2. Spark UI connection kind in the Add data dialog (the backend kind `spark` exists).
3. A DECISIONS.md ADR (docs/revamp is archive; recorded here instead). Dependency audit of transitive packages (see above).
4. Known code gaps from the first session are unchanged:
   - The training sample is drawn synchronously in `dispatch_run`.
   - DuckDB `dedupe` does not guarantee which row is kept.
   - As-of joins have no `nearest` or tolerance.
   - `control_pct` is unsupported in partitioned batches.
   - Dask full fit scatters from the server.
5. Nothing has ever been run: expect first-run fixes in the backend and in the vitest files (typecheck included).

## Session 2026-12-09 (Mac), follow-up

Branch `feat/studio-v2-scale` (worktree `.worktrees/sv2-scale`), 3 more commits (736665efe, 038c6d140, ea66a83ef). Never pushed.

Done:
- Agent routes `/agent/scale/*` (claim with lease, heartbeat with cancel flag, input, model, streamed output, fail), reusing compute-agent bearer auth; agents advertise `frameworks.scale_v1` (409 `scale_agent_not_capable` otherwise). Agent client loop claims a partition before the normal long poll.
- Sweeper: scheduler job `system:scale-sweep` (`PYCARET_SCALE_SWEEP_INTERVAL_SECONDS`, default 60) requeues expired partitions or fails them after max attempts, then finalizes the batch.
- Spark connection kind in Add data / Connections (en+es, HelpTip `data.sparkConnect`, vitest).
- Code gaps closed: dedupe now deterministic (QUALIFY row_number, order from preceding sort else all columns); as-of joins support `tolerance_days` and `nearest`; `control_pct` supported in partitioned batches; training sample for datasets over `PYCARET_SCALE_SYNC_SAMPLE_MAX_ROWS` is drawn in a job (`POST /scale-datasets/{id}/training-sample`, run answers 409 `scale_sample_not_ready` until ready).
- `infra/docker/Dockerfile.api` syncs `--extra scale` (DuckDB, MIT); Dask/Ray/Spark stay out of the image.
- Tests written, not run: `services/api/tests/test_scale_agents.py`, additions to `test_scale_core.py`, `connectionForm.helpers.test.ts`, `scale/SparkHelp.test.tsx`.
- Checks, run inside Docker (`mymlflow-pytest` image, read-only mount): ast.parse of changed .py, json.load of locale JSON, no control bytes or conflict markers in the diff.

NOT done / remaining:
- No test suite, typecheck or lint was run (owner rule); the new tests and the nearest as-of SQL are unverified at runtime.
- Dask full-fit still scatters transformed partitions from the server (bandwidth-limited); documented limitation.
- `uv.lock` unchanged this round (no new deps); transitive licenses of dask/ray/pyspark not audited.
- Earlier host-side python/uv runs happened before the Docker-only rule.

## Branch tests (Docker) 2026-12-09
- scale-py1 (scale tests + error_codes + public_api + mcp/sdk tests): 9 failed, 1243 passed. Fixed in code/tests: ScaleError pass-through code in recipes.py, 2 scale codes stored in dicts added to tests/_error_codes.py EXTRA, orphan string scale_dataset_too_large_for_memory removed (en/es), stale pushdown test expectation, as-of test table/view name clash.
- scale-ci1: eslint `.` fails only on pre-existing plain JS (notebook-bridge, public/theme-init.js), not this branch. scale-ci2: 2 web test failures (ambiguous button query, racy select) fixed. scale-ci3 (tsc, eslint src, vitest): 19/19 passed.
- scale-py2 (rerun of the fixes) was cancelled while queued: branch runs cancelled; covered by campaign c1. The py fixes are committed but not verified in Docker.
