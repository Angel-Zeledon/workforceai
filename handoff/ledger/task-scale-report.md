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
