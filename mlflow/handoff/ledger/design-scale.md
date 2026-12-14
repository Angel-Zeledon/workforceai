# design-scale — data at scale (WAVE13-SCALE)

Branch `feat/studio-v2-scale` (worktree `.worktrees/sv2-scale`), base int20 `dc771df7`.

## Problem

Everything is pandas in memory. SQL sources stop at `sql_query_max_rows` (1M); uploads are converted to CSV
(64 MB / 10M rows); profiling, Data Doctor and data prep load the whole table (Data Doctor samples 100k);
training reads one CSV; a batch prediction reads one file (`batch_max_rows` 1M) on one worker thread.
Parity target: Databricks/Spark, SageMaker Processing, Vertex+BigQuery, Azure ML parallel jobs = data that does not fit
in RAM is stored partitioned, statistics run without loading it, AutoML trains on a sample with the size shown, some
algorithms see all rows, batch scoring is split in partitions processed in parallel and resumable.

## What exists (checked, extended, not duplicated)

| Area | Found | Extension |
|---|---|---|
| Drivers `datasources/*` | `read_full` only, capped by `sql_guard.run_guarded_query` | `scale/extract.py` streams the same guarded read-only, time-bounded query with server-side cursors (`fetchmany`), Snowflake `fetch_pandas_batches`, BigQuery pages, file readers by batch. Same lexer, same session guards. |
| `sql_guard` | 7 dialects, derived-table LIMIT | + `spark` dialect (backticks, no `$`, no doubled quotes, `reflect`/`java_method` refused). Push-down SQL is generated over the validated query as a derived table and re-validated. |
| Object store `storage/*` | put/get/open bytes | Partitioned Parquet under `scale/<ws>/<dataset>/part-NNNNN.parquet` + `_manifest.json`; S3 parts cached on local disk (bounded) for DuckDB. |
| Profile / Data Doctor / dataval | pandas, Data Doctor samples 100k | Out-of-core profile (`scale/profile.py`): partition-by-partition mergeable stats (count, nulls, min/max/mean/std, top values, KMV distinct sketch, histogram in a second pass). `column_stats()` is the thin interface the DATAVAL branch can call. |
| Data prep `dataprep/*` | isolated child process, pandas | `scale/recipes.py` compiles a recipe (filter, select, rename, sort, dedupe, sample, group_by, union, join incl. as-of, unpivot, pivot) to DuckDB SQL over the Parquet parts and writes a new partitioned dataset; `compute` falls back to pandas only when the memory estimate fits. |
| Runs `runs/dispatch.py` / orchestrator | `data_source_path` = one CSV | A source with a ready scale dataset trains on a sample CSV (stratified / time-aware / random) written under the workspace upload prefix; snapshot gets `scale` = full rows, sample rows, strategy. |
| Follow-on actions (`TrialActionSpec`) | tune / ensemble / calibrate | New action `full_fit`: refit a supported algorithm on every row (partial_fit, XGBoost external memory, Dask for XGBoost/LightGBM when a cluster is configured). New trial kind `full_data`. |
| Batch `batch_predictions.py` | one file, one thread | `scale/batch.py`: partitioned batch over a scale dataset; one task per partition, run by queue workers, local threads, or compute agents (new `scale` agent routes); resumable; decision rule + opt-out per partition. |
| Compute agents | trial jobs only (claim, data, artifacts, finish) | Separate routes `/agent/scale/*` for partition scoring; only agents that advertise `frameworks.scale_v1` get them. Agents return predictions as Parquet (data, never a pickle), so the quarantine model is unchanged. |
| HPO branch | `TrialLauncher` interface | `scale/backends.py` `ExecutionBackend` (`local`, `queue`, `ray`, `dask`); Ray and Dask are interface + lazy import only. |

## Data model

* `scale_datasets` — one partitioned Parquet materialization: workspace, data_source_id (nullable for outputs),
  origin (`extract` | `recipe` | `batch_output`), status (`queued|running|ready|failed`), uri_prefix, n_rows, n_columns,
  n_partitions, bytes, schema_json, partitions_json (rows/bytes per part), stats_json (profile cache), truncated,
  error, job_id, filters_json (push-down spec), created_by, timestamps.
* `scale_tasks` — one unit of distributed work (a batch partition): batch_prediction_id, index, status
  (`queued|running|succeeded|failed`), attempts, row_count, input_uri, output_uri, agent_id, lease_until, error,
  timings. Progress = succeeded / total; resume = re-queue `failed` and expired `running`.
* `BatchPrediction` is reused (`input_format="scale_dataset"`, `options.scale={dataset_id, partitions, backend}`), so
  the existing list/download routes, lineage and UI keep working.
* `DataSource.config.scale_dataset_id` points to the active materialization (server-only key).
* New driver kind `parquet_dataset` (a derived or output dataset that only exists partitioned). Its `read_full` refuses
  with `scale_dataset_too_large_for_memory` past the memory budget instead of risking an OOM.
* New driver kind `spark` (Spark Connect, Databricks included): read, list tables, introspect, batched read,
  push-down, write predictions to a table. `pyspark` is an optional extra.

Migration `a7c3e9b1d5f2` after `f1a3c5e7b9d2` (reversible, SQLite + Postgres).

## API (tag `data-scale`; agent routes under `compute-agent`)

```
GET  /workspaces/{ws}/scale/limits                    caps, memory budget, engines available
GET  /data-sources/{id}/scale                         size, partitions, memory estimate, fits / out-of-core, active dataset
POST /data-sources/{id}/scale/materialize             {filters?, columns?, on_cap: fail|truncate} -> 202 dataset
GET  /scale-datasets/{id}                             status, partitions, bytes
DELETE /scale-datasets/{id}
GET  /scale-datasets/{id}/profile                     out-of-core profile (cached)
POST /scale-datasets/{id}/sample-preview              {strategy, rows, target?, time_column?} -> plan + distribution
POST /data-sources/{id}/scale/pushdown-preview        {filters, columns, group_by, aggregations} -> SQL + rows
POST /scale-datasets/{id}/prepare                     {recipe} -> 202 new dataset (out-of-core data prep)
GET  /runs/{id}/scale                                 training data plan: sample vs full rows, per-algorithm label
POST /runs/{id}/trials/{trial_id}/full-fit            -> 202, follow-on trial kind full_data
POST /deployments/{ref}/batch/partitioned             {data_source_id|scale_dataset_id, partition_rows?, backend, output} -> 202
GET  /batch-jobs/{id}/partitions                      progress per partition
POST /batch-jobs/{id}/resume                          re-queue failed / stale partitions
POST /agent/scale/claim | GET /agent/scale/tasks/{id}/input | GET .../model | PUT .../output | POST .../finish
```

Roles: reads = workspace member; writes = `require_workspace_writer` (demo blocked). Expensive routes rate limited.

## Training on large data

* Sample size: `plan_params.sample_rows` or `scale_automl_sample_rows` (default 200k, max `scale_automl_sample_max_rows`).
  Strategy auto: classification -> stratified on the target (every class kept, a floor per class); time series ->
  most recent rows in order; with a date column -> time-ordered sample; else random. Seeded, reproducible.
* The run shows "Trained on 200,000 of 48,000,000 rows (stratified)". Leaderboard rows show "All rows" only on
  full-data trials; the run endpoint lists which algorithms can be refit on all rows:
  - classification: `svm` (SGD), `nb` (GaussianNB), `mlp`, `xgboost` (external memory or Dask), `lightgbm` (Dask)
  - regression: `par`, `mlp`, `xgboost`, `lightgbm` (Dask)
  - others: sample only (stated).
* Full fit: preprocessing stays the one fitted on the sample (said in the UI); the estimator sees every row except a
  deterministic 10 % validation slice used to measure the full-data model (capped rows), so its metrics are honest.

## Distributed batch scoring

Partition = one Parquet part (default `scale_batch_partition_rows` 250k, lowered automatically from the memory
budget). Backends: `auto` (queue workers when Redis, else local threads), `agents` (compute agents with `scale_v1`),
`ray` (interface). A task lease expires after `scale_task_lease_seconds`; expired tasks are re-queued on the next
claim/progress call (resumable). Output = partitioned Parquet + a single file when rows <= `batch_max_rows`, or a
Spark table (`output.kind=spark`). Monitoring records a capped sample (`scale_monitor_sample_rows`).

## Guardrails (OOM)

* `memory.estimate(schema, rows)` from Arrow types (strings sampled), x `scale_pandas_overhead` (2.5).
* Budget = `scale_memory_budget_bytes` or 40 % of detected RAM (cgroup aware). Every in-memory load (read_full of a
  `parquet_dataset`, compute step fallback, single-file output, sample) is admitted against it, else coded 413.
* Partition rows derived from the budget; DuckDB `memory_limit` + `temp_directory` so it spills to disk.
* Caps: `scale_extract_max_rows` (safety, 200M), `scale_eval_max_rows` (evaluation accounts via `PlanLimits.max_scale_rows`
  2M), `max_scale_batch_rows` (evaluation 1M), `scale_local_cache_max_bytes` (disk), extraction timeout.

## UI

* Data profile page: "Data size" card — rows, columns, size on disk, partitions, memory estimate vs budget, status
  (fits in memory / processed out-of-core), "Prepare for large data" (materialize, with on-cap choice), out-of-core
  profile table, sampling preview (strategy, size, class distribution before/after).
* Run page: "Training data" banner (sample vs all rows) + "Refit on all rows" per supported algorithm.
* Batch predictions: "Large file" mode (choose dataset, backend), partition progress bar, Resume.
* Add data: Spark / Databricks connection kind.
* HelpTips on: partition, out-of-core, memory estimate, stratified sample, time-aware sample, push-down, full-data refit.

## Dependencies (permissive only)

* `duckdb` (MIT) — core: SQL over Parquet with spill to disk (recipes, push-down preview over files).
* Optional extras: `scale-distributed` = `dask[distributed]` (BSD-3); `scale-ray` = `ray` (Apache-2.0);
  `spark` = `pyspark[connect]` (Apache-2.0). Polars not added (DuckDB + PyArrow cover it; one engine less).

## Not built / open

* Spark as an execution backend for training (only data source + batch target).
* Full fit on compute agents: an agent-produced pickle would bypass the quarantine model; agents only score.
* Ray backend is an interface (`RayBackend`) with lazy import; not exercised in tests without ray.
* Data Doctor keeps its own 100k sample; DATAVAL can call `scale.profile.column_stats()`.
