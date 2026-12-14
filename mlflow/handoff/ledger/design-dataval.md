# design-dataval (WAVE11-DATAVAL, 2026-12-09)

Branch feat/studio-v2-dataval (from int20 dc771df7). Own implementation; no new dependency (pandas/numpy only).

## What already exists (extended, not duplicated)
- `Dataset` rows = versions of a DataSource (version, schema_json, row_count, content_hash, schema_changes, trigger, status active|held). Written by `data_refresh` (`_refresh`, `_register_stored_upload`). `diff_schemas` / `is_breaking` already compare columns.
- `Lineage` edge table + `record_lineage()` (data_source->run trained_on, experiment->run, run->trial, run->registered_model_version produced, rmv->deployment deployed_from, data_source->deployment batch_predict_input, deployment->batch_prediction, data_source->data_source derived_into) and `GET /workspaces/{id}/lineage` + `LineagePanel` (SVG).
- `notifications._fire_webhook/_send_email`, `ScheduledJob` + `scheduler.JOB_HANDLERS`, `drift_monitor._psi/_psi_categorical`, `data_doctor` (one-shot findings, untouched), `read_source_frame`.

## 1. Validation suites (package `pycaret_server/dataval`)
Tables `data_suites` (workspace, data_source, name, rules JSON, stage policy JSON, reference version, enabled) and `data_suite_runs` (suite, data source, dataset version, stage, status pass|warn|fail|error, counts, per-rule results JSON, blocked, duration).
Rules (`rules.py`, pure functions over a DataFrame): column_exists, column_type, not_null, unique, range, allowed_set, regex (length cap + nested-quantifier refusal), row_count, freshness, distribution (PSI or KS vs reference version, warn/fail thresholds), cross_column (compare op), required_if. Each rule has `severity` warn|fail; a violated rule yields that severity, else pass. Suite status = worst rule.
Stage policy per suite: `ingest | refresh | train | batch_score | schedule` each `off | warn | block`. Default warn. `block`: refresh/ingest holds the new version (existing "held" state, accept endpoint releases it; first version cannot be held), train raises 422 `data_validation_blocked` before any Run row exists, batch/scheduled scoring fails the run with the same code. Gates never fail a refresh by themselves (validation errors are recorded as status `error`).
Suggest: `POST /data-sources/{id}/validation/suggest` profiles the current data and proposes rules (not saved).
Alerts: webhook `data_validation.failed` / `data_validation.warning` + email kind `data_validation_failed` through the existing seam, once per failing run on gated stages and scheduled runs.
Schedule: `ScheduledJob(kind=data_validation, target_id=suite)`, hourly/daily/weekly via `PUT .../schedule` (same min-interval check as refresh).
Evaluation caps (PlanLimits): `max_validation_suites` (10), `max_validation_runs_per_day` (50) per workspace; 402 `validation_suite_limit`, 429 `validation_daily_run_limit`. Cached gate results (same version + same rules, no freshness rule) do not count as runs.

## 2. Dataset versioning
New columns on `datasets`: `parent_id` (previous version of the same source, set by a mapper `before_insert`, back-filled by the migration), `source_kind` (kind of the data source when the version was made). Immutability: a mapper `before_update` guard refuses changing version, data_source_id, workspace_id, parent_id, content_hash, schema_json, row_count, byte_count, trigger once set (status, snapshot_uri, sample_uri pruning and None -> value back-fills stay allowed) -> `DatasetVersionImmutable`.
API: `GET /data-sources/{id}/versions`, `GET .../versions/{dataset_id}`, `GET .../versions/diff?from=&to=&key=`: schema diff (reuse `diff_schemas`), per-column stat diff (null %, min/max/mean, distinct, from the files when kept, else from stored schema), row count/hash, and row diff by key columns (added / removed / changed counts + up to 20 samples each) when the key is given and both files are still stored (500k row cap, else `rows.available=false` with reason).
Runs stamp the version they trained on (`Run.snapshot.dataset_version`: id, version, content_hash).

## 3. Lineage graph (`dataval/lineage.py`)
Typed graph built per workspace from FKs (no backfill needed) + stored `Lineage` edges: data_source -> dataset_version (has_version), dataset_version -> dataset_version (parent), dataset_version/data_source -> run (trained_on), pipeline_spec -> run (recipe), run -> trial (contains), trial -> model version (produced), run -> model version (produced), model version -> deployment (deployed_from), deployment -> prediction run / batch (scored). Node cap 5000.
API: `GET /workspaces/{ws}/lineage/graph?node_kind&node_id&direction=up|down|both&depth` (nodes with labels + edges) and `GET /workspaces/{ws}/lineage/impact?node_kind&node_id` (downstream closure grouped: runs, model versions with registered model name, deployments with slug/status, predictions) = "which models are affected if this source changes". UI: Lineage panel gets an impact card for the focused node; Data validation panel per data source.

## Not built
Row-level quarantine of bad rows, column-level lineage, cross-workspace lineage, custom Python rules (no code execution), streaming validation.
