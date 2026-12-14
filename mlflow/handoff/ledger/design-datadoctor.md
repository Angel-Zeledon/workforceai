# Design: Data doctor (DATADOCTOR, 2026-12-06)

Branch `feat/studio-v2-datadoctor` (worktree `sv2-datadoctor`). Market row 6: automatic pre-training audit, plain words, one-click fixes.

## What exists and is reused (nothing recomputed twice)
- `api/profile_signals.py`: `leakage_signals_with_meta` (NMI / Pearson, capped to 50k rows / 200 features), `class_balance`, `duplicate_column_groups`, thresholds. The doctor calls these.
- `runs/result_checks.leak_suspects` (a column that alone determines the target), `runs/run_preflight._is_row_id`, `runs/number_text.parse_number_text` (numbers stored as text), `pycaret.steps.dtypes.infer_kind` (dates as text), `runs.preflight.MIN_ROWS`, `run_preflight.FEW_ROWS`.
- `run_preflight` (train step, `POST /pipeline-specs/{id}/preflight`) judges the *run* (steps, folds, algorithms). The doctor judges the *dataset + target*, before any pipeline exists. Overlap (leak, ID, numbers as text) is intended: same facts, same fix vocabulary (`drop_columns`, `drop_rare_classes`, `set_folds`, handled by `components/preflight/preflightFixes.applyFix`, extended with `add_step`, `set_class_weight`).
- Loading a data source frame: extracted from `_dataset_profile_cached` into `data_sources.read_source_frame` (same errors), used by profile and doctor.
- Web: `PipelineDataStage` (data stage of the flow bar), `DataProfile` page (data source page), `ReviewStage` (train step), `HelpTip`/`help/data.json`, `preflightFixes`.

## Checks (code -> severity, fix)
| code | rule | severity | fix |
|---|---|---|---|
| `target_missing_values` | target has nulls (share) | blocker if >=50% of rows, else warning | none (rows are left out when training); info only |
| `too_few_rows` | rows < 10 blocker; < 50 warning | | none |
| `target_leak` | column alone determines target (`leak_suspects`) or leakage score >= 0.95 | blocker | `drop_columns` |
| `target_leak_suspect` | leakage score 0.80-0.95 | warning | `drop_columns` |
| `target_name_derived` | column name contains the target name as a token (`price_log`, `churned_flag`) and association >= 0.5 | warning | `drop_columns` |
| `after_outcome` | column that is null (or non-null) in step with the target (null-indicator NMI >= 0.9: "only filled in after the outcome"); a date column whose name says closed/cancelled/refund/... (>= 0.6 = blocker, name only = info) | blocker/warning/info | `drop_columns` |
| `id_like` | one distinct value per row (string or whole number), or >= 98% distinct, or sequential integer | warning | `drop_columns` (the pipeline has no separate "ID role": leaving the column out is how it is marked) |
| `constant_column` / `near_constant` | 1 value / top value >= 99.5% | warning / info | `drop_columns` |
| `many_nulls` | null share >= 50% | warning (>= 80% too) | `drop_columns` when >= 80% |
| `some_nulls` | 5% .. 50% nulls, feature columns | info | `add_step imputation` (median numeric, most_frequent text) |
| `class_imbalance` | classification, majority/minority >= 3 info, >= 10 warning | | `set_class_weight` (class_weight=balanced on lr, svm, rf, et, dt entries; manual params) |
| `rare_classes` | a class has 1 row blocker; 2..9 rows warning | | `drop_rare_classes` / `set_folds` |
| `duplicate_rows` | >= 1% info, >= 10% warning | | none (no step removes rows) |
| `dates_as_text` | text column where >= 90% parse as dates | warning | `add_step date_extraction` (the step reads text dates) |
| `numbers_as_text` | `parse_number_text` succeeds | warning | `add_step change_dtype float` only when plain `float()` parses every value, else no fix and "clean the file" |
| `high_cardinality` | text/category with > 50 values, < 98% distinct | info | `add_step frequency_encoding` |
| `time_order` | a date column exists and the target drifts between the early and late half (class share +-15 pts, or mean shift > 0.5 sd), or rows are sorted by date | warning / info | none: the validation settings have no time-ordered strategy; explained only |

Checks never need an LLM. Severities: `blocker` (training would be refused, or the score is meaningless), `warning`, `info`. Blockers are shown first and never disable Train; the user may dismiss a finding with a reason.

## API
`GET /api/v1/data-sources/{id}/doctor?target_column=&task=` -> `DoctorReport`:
```
{data_source_id, target, task, rows, rows_used, columns, columns_used, sampled, truncated, skipped:[codes], elapsed_ms, cached,
 counts:{blocker,warning,info}, findings:[{key, code, severity, columns, params, message, why, fixes:[{action, params}], dismissed:{reason,at}|null}]}
```
- Auth like `/profile`: workspace membership (`_require_profile_access`; SQL sources need the SQL role). Read-only, so viewers may call it.
- Rate limit per user (`rate_limit_doctor_user` 60 per 300 s, scope `doctor`), 429 coded.
- Caps: rows sampled to 100 000 (seeded, stratified by a discrete target), columns capped at 300 (target + the first 299 by position), time budget 2.5 s checked between checks (remaining checks listed in `skipped`, `truncated: true`).
- Cache: process-local, keyed by (data source id, file stamp or "remote", target, task, doctor version); cleared by `invalidate_profile_cache` (refresh, delete, connection change). Dismissals are not cached (merged at read time).
- `message`/`why` are English; the web localises from `code` + `params` (`data:doctor.*`, es + en), like `warningText`.
- Dismissals: `POST /data-sources/{id}/doctor/dismissals {key, reason (3..300)}` (writer role of the workspace; demo accounts blocked by the usual write guard), `DELETE .../dismissals?key=` (restore), listed inside the report. Table `data_doctor_dismissals` (user_id, data_source_id, key, reason, created_at; unique user+ds+key), migration on head `c5f1a8d3e7b9`. `key` = `code:col1,col2`. Per user, like recommendation dismissals; dismissal never blocks or alters training.
- New error codes (en+es in `errors.json`): `data_doctor_target_not_in_dataset` (422), `data_doctor_bad_task` (422), `data_doctor_dismissal_reason_required` (422) + 429 rate limit via existing limiter.
- OpenAPI summaries/descriptions; public docs: `apps/site/content/docs/{en,es}/guides/data/data-doctor.mdx` and a line in the API docs overview.
- MCP: tool `check_dataset` (read-only) next to `profile_dataset`; SDK `client.datasets.doctor()`.

## UI
- Component `DataDoctor` (`components/doctor/`): header with counts, findings grouped blocker/warning/info, each row = icon, sentence, affected column chips, "?" HelpTip (why it matters, `help/data.json` `doctor.*` keys), fix buttons ("Leave out `id`"), "Dismiss" (reason input) and "Undo dismiss". Applies a fix through `applyFix` (pipeline) on the pipeline pages; on the data source page (no pipeline) fixes are shown as "what to do" text with a "Start a pipeline with this data" hint, no silent change.
- Placement: (1) data source page `DataProfile` above the quality panel; (2) pipeline Data stage `PipelineDataStage` (own panel, with fixes applicable); (3) Train step `ReviewStage`: compact summary row ("Data doctor: 1 blocker, 2 warnings") with expand, blockers visible, Train stays enabled. The flow bar's Data stage gets a `problem` state when the doctor has an open blocker.
- Compact, 375 px, light/dark, lucide icons, Geist, no emojis.

## Limits and open questions
- Fixes that need a new step ids are stable (`imputation`, `date_extraction`, `change_dtype`, `frequency_encoding`, `drop_columns`).
- Time ordering cannot be fixed in one click (no time-ordered CV in the validation settings): explained only. Duplicate rows likewise (no row-removal step). Both are called out in the report as product gaps.
- Remote (SQL) sources are re-read on a cache miss: same cost model as `/profile`.
