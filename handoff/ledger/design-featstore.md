# Design note — Feature store (WAVE11-FEATSTORE)

Branch `feat/studio-v2-featstore` (from int20 `dc771df7`), worktree `.worktrees/sv2-featstore`.
Own implementation from the concepts public docs describe (feature views/groups, offline/online stores,
point-in-time joins, materialization, feature serving). No code, text or UI copied from any product; no new
dependency (pandas `merge_asof` does the point-in-time join, APScheduler is already the scheduler).

## What already exists (extended, not duplicated)

| Existing piece | How the feature store uses it |
|---|---|
| `DataSource` / `Dataset` (any driver: CSV, Parquet, Postgres, MySQL, BigQuery, HTTP...) + `api.data_sources.read_source_frame` | A feature view is defined **over a data source**; materialization and offline joins read it through the same driver code (same SQL guard, row caps, secrets). |
| `ScheduledJob` + `scheduler.JOB_HANDLERS` (APScheduler) + `/schedules` API + `check_schedule` | New job kind `feature_materialize` (target = feature view). The view's schedule is stored as a normal `ScheduledJob` row, so it also shows in the generic schedules list and obeys the evaluation minimum interval. |
| `drift_monitor._score_features` (PSI / chi2 / categorical PSI) | Per-feature drift of every materialization vs the view's baseline sample. No new drift math. |
| `Lineage` table (open `source_kind`/`target_kind`) | Edges `feature_view -> training_set`, `training_set -> data_source`, `feature_view -> deployment`. Model lineage is derived: training-set data source -> experiments / pipeline specs -> runs -> pipelines -> deployments. |
| Deployment predict (`_execute_prediction`), batch predictions (`execute_batch`), scheduled predictions (`pred_schedules.runner._predict`) | One hook `featstore.lookup.enrich_*` fills declared feature columns from the online store before the model's column check, so callers can send only the entity key. |
| Project roles (`project_access`), `require_workspace_writer`, demo accounts | Same rules: a view may belong to a project (project roles apply) or be workspace-wide (members read, non-read-only roles write). Demo accounts cannot write. |
| Evaluation limits (`PlanLimits`, `account_limits`, billing usage list) | Two new caps: `max_feature_views` (10) and `max_online_feature_rows` (100 000 per workspace). Shown in the usage list. |
| Redis | Only an optional extra for the run queue, not always present. **Online store = a table in the app database** (`feature_online_rows`, Postgres in production, SQLite in dev), unique index on `(feature_view_id, entity_key)`: one indexed read per lookup. |

Nothing feature-store-like existed (grep for feature store / feature view / feature group: only spec docs).

## Data model (one migration after `f1a3c5e7b9d2`, reversible, SQLite + Postgres)

- `feature_views` — one row **per version**: `workspace_id`, `project_id?`, `name`, `version`, `is_latest`,
  `description`, `owner_id`, `tags[]`, `data_source_id`, `entity_keys[]`, `timestamp_column?`,
  `features[{name, dtype, description}]`, `ttl_seconds?` (lookback), `online_enabled`, `status`
  (active/archived), freshness bookkeeping (`last_materialized_at`, `last_materialization_status`,
  `last_error_code`, `online_row_count`, `newest_event_at`), `stats` (latest per-feature statistics),
  `baseline` (value sample per feature from the first materialization, for drift), `schedule_job_id`.
  Unique `(workspace_id, name, version)`. A definition change (source, keys, timestamp, features, TTL)
  creates version N+1 (the old one stays readable and keeps serving deployments pinned to it);
  description / owner / tags / online flag / schedule are edited in place.
- `feature_online_rows` — `feature_view_id`, `workspace_id`, `entity_key` (canonical JSON of the key
  values as text), `values` (JSON), `event_at?`, `materialized_at`. Unique `(feature_view_id, entity_key)`.
- `feature_materializations` — history: trigger (manual/schedule), status, rows read/written, error code,
  started/finished, `stats`, `drift` (per-feature PSI vs baseline).
- `feature_training_sets` — name, label data source, entity/timestamp mapping, feature refs
  `[{feature_view_id, features[]}]`, output data source (a new CSV dataset), rows, match counts per view.
- `deployment_feature_lookups` — `deployment_id`, `feature_view_id`, `features[]`, `key_map`
  `{entity_key: request_field}`.

## Behaviour

- **Point-in-time join (offline)**: for each label row `(keys, t)` and each view, take the newest feature
  row with the same keys and `event_at <= t` and, when the view has a TTL, `event_at >= t - ttl`
  (pandas `merge_asof` by keys, backward). Never a feature value from after the label time (no leakage).
  Views without a timestamp column are static tables (plain left join on the keys, last row wins).
  Name clashes are prefixed `<view>__<feature>`. Result saved as a new CSV dataset (normal limits:
  dataset count, size, rows/columns) usable by experiments and the pipeline builder.
- **Materialization (online)**: read the source, keep the newest row per entity key (by event time),
  upsert into `feature_online_rows`, delete keys gone from the source, record statistics + drift and
  freshness. Manual (`POST .../materialize`) or scheduled (`feature_materialize` job). Refused past the
  online-row cap. Lookup ignores a row older than the TTL (counts as missing, reported).
- **Freshness**: `fresh` / `stale` (no successful materialization within 2x the schedule interval, or
  24 h without a schedule) / `never`; newest event time shown.
- **Online lookup**: `POST /feature-views/{id}/online` `{entities: [{key: value}]}` -> values + missing.
  Deployments declare lookups; predict / batch / scheduled predictions fill missing feature columns from
  the online store (values the caller sends win). Response adds `feature_lookup: {found, missing}`.
- **Statistics + drift**: count, nulls, distinct, min/max/mean/std/quantiles (numeric) or top values
  (categorical); drift per feature with the existing PSI code, `drifted` when PSI >= 0.2.
- **Lineage**: per view: training sets, datasets they produced, experiments / pipeline specs / runs
  trained on them, pipelines, deployments (via training data or via lookups).
- **Catalog/search**: list with `q` (name, description, feature names, tags), tag and project filters.

## API (tag `feature-store`, all under `/api/v1`)

`GET|POST /workspaces/{ws}/feature-views`, `GET|PATCH|DELETE /feature-views/{id}`,
`GET /feature-views/{id}/versions`, `POST /feature-views/{id}/materialize`,
`GET /feature-views/{id}/materializations`, `GET /feature-views/{id}/stats`,
`POST /feature-views/{id}/online`, `GET /feature-views/{id}/lineage`,
`GET|POST /workspaces/{ws}/training-sets`, `POST /workspaces/{ws}/training-sets/preview`,
`GET /training-sets/{id}`, `GET|PUT|DELETE /deployments/{id}/feature-lookups`.
Writes: editor (project) or non-read-only workspace member; demo accounts 403; rate limit on
materialize / training-set builds / online reads.

## Other surfaces

SDK (`packages/sdk-python`): `create_feature_view`, `get_feature_view`, `list_feature_views`,
`materialize_feature_view`, `build_training_set`, `get_online_features`, `set_feature_lookups`.
MCP read tools: `list_feature_views`, `get_feature_view`, `get_online_features`.
UI: Feature store page (catalog + search, detail with features, freshness, stats/drift, versions,
lineage, online lookup try-out), create dialog, deployment "Feature lookups" card, pipeline builder data
picker option "From the feature store" (build a training set, then use it). en + es, HelpTips.
Docs en + es page.

## Limits

Evaluation: 10 feature views (latest versions, not archived), 100 000 online rows per workspace.
Install-wide: 200 features per view, 5 entity keys, 20 views per training set, 1 000 entities per
online call, label table read with the same driver row caps.

## Not built / open questions

- Streaming / push ingestion and on-demand (request-time) transformations: not built.
- Feature transformations are columns of the source (use Data prep recipes to derive them first).
- Online store in Redis: not built (the DB table is enough at evaluation scale; a Redis backend can sit
  behind `featstore.online`).
