# design-dataprep: "Prepare data" recipes that build a derived dataset (2026-11-30)

Branch `feat/studio-v2-dataprep`, worktree `sv2-dataprep`, migration head at branch start `b3e7c1a9d5f2` (a new revision is added only if the model needs it; see 3).

## 1. What
A recipe (JSON, `version: 1`) turns one or more existing datasets into a NEW dataset of kind `derived`. It is computed BEFORE training (pipelines see an ordinary dataset). Training-time steps (`packages/engine/pycaret/steps`, fitted on the training split, replayed at predict time) are a different thing and stay untouched; the UI says so and warns about leakage.

## 2. Recipe
```
{"version":1, "target": null|"col",            # optional: the column you will predict (turns on leakage checks)
 "inputs":[{"alias":"orders","data_source_id":"..."}],
 "steps":[{"id":"s1","op":"filter","source":"orders", ...}, ...],   # source defaults to the previous step (first: first input)
 "output":"s3"}                                 # default: last step
```
Steps form a small DAG (a join may use any input or earlier step as its right side, so "summarise B, then join to A" works). Ops: join (inner/left/right/outer, multi-key, optional `as_of` by date, `coerce_keys`), union, filter (conditions all/any, no code), select (keep/drop), rename, group_by (count, sum, mean, min, max, median, nunique, first, last), pivot, unpivot, compute (expression), sort, dedupe, sample.
Expression language: numbers, text in quotes, `[col name]`, + - * / % ^, comparisons, and/or/not, `if(c,a,b)`, `coalesce`, `isnull`, `year/month/day/dayofweek/hour/quarter`, `days_between`, `lower/upper/trim/len/contains/startswith/endswith/concat/replace`, `round/floor/ceil/abs/sqrt/log/least/greatest`, `to_number/to_text/to_date`. Hand-written tokenizer + Pratt parser -> AST -> pandas evaluation. No eval/exec, no attribute access (`.` is not a token), dunder names refused, unknown function refused, caps: 1000 chars, 300 nodes, depth 40, exponent |e| <= 64, deadline checked per node.

## 3. Data model
No new table. `DataSource(kind="derived")`: the result is a CSV in the object store (key `data-sources/<ws>/<uuid>.csv`), `config = {path, sha256, size_bytes, rows, columns, recipe, inputs:[{alias, data_source_id, name, sha256, rows}], status: building|ready|failed, error, computed_at, warnings, steps, auto_recompute}`. `derived` joins `UPLOAD_KINDS` (storage, purge, authorisation, delete work unchanged) and shares `CsvUploadDriver`; the places that said `== "csv_upload"` (runs, profile, notebooks, pipeline specs, LLM advice) accept `CSV_KINDS`. Each compute also writes a `Dataset` version row and `Lineage` edges `data_source -> data_source (derived_into)`. => no migration needed (kind is a free string column).

## 4. API (coded en+es errors, OpenAPI, same roles)
- `GET /data-prep/schema`: ops, functions, caps (for UI and agents).
- `POST /workspaces/{ws}/data-prep/preview` (member, rate limited): runs the recipe on the first `dataprep_preview_input_rows` of each input; returns per step rows in/out, columns, first rows, warnings, and the first error (HTTP 200, the UI shows it on the step).
- `POST /workspaces/{ws}/data-prep` (editor+, plan dataset count): creates the source `building`, queues a `dataprep_run` job (Redis worker, or one background thread without Redis). 202.
- `PUT /data-sources/{id}/recipe`, `POST /data-sources/{id}/recompute`: same job. `GET /data-sources/{id}/derivation`: status, recipe, inputs (exists, stale), dependents, upstream lineage. `auto_recompute`: when an input is refreshed (`POST /data-sources/{id}/refresh`) its derived datasets are queued.
Caps (settings, plus the plan's `max_dataset_rows/columns/bytes/count` on the result): inputs, steps, rows, cells, pivot width, memory estimate, time (cooperative deadline between steps and per expression node), concurrent builds per workspace. Join output size is computed from key counts BEFORE merging.

## 5. Warnings (not errors, coded, en+es in `data.json`)
`join_duplicate_keys`, `join_many_to_many`, `join_rows_multiplied`, `join_no_match`, `join_null_keys`, `join_coerced_keys`, `union_columns_differ`, `filter_empty`, `leak_target_aggregate`, `leak_target_expression`, `leak_time_unaware_join` (summary table built from a table with dates joined back to a table with dates without an as-of join), `leak_future_as_of` (direction forward/nearest).

## 6. UI
Datasets page gets "Prepare data" (AllDatasets header). Page `/workspaces/:wsId/prepare` (new) and `/workspaces/:wsId/prepare/:dataSourceId` (edit): step list reusing the Columns-step card look; add-step menu; per step a form, row counts "1,200 -> 980", first rows table under each step (horizontal scroll at 375 px), warnings as inline notes, save = name + "Create dataset". Dataset page of a derived source shows "Built from" with links, stale badge, Recompute. Pipeline Studio's dataset strip shows "Built from A, B".

## 7. Open questions
Hard process kill for runaway pandas calls (like share render) is not done: caps are cooperative + pre-checks. Non-file sources (databases) are not yet accepted as inputs (datarefresh snapshots are not in this branch). SQL pushdown for large databases is out of scope.
