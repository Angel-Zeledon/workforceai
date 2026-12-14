# design-autofe: automatic feature engineering (2026-12-06)

Branch `feat/studio-v2-autofe`, worktree `sv2-autofe`. No migration (the job lives in an existing `jobs` row).

## 1. What
"Suggest new columns": the system proposes a bounded set of new features for a dataset + target, measures with a quick cross-validation whether each one helps, explains the result in plain words, and the user ticks which to keep. Kept features become ordinary pipeline steps (visible in the column board / step list, editable, exported with the model). Runs as a background job; cancellable; capped.

Not duplicated: `feat/studio-v2-dataprep` (read only) builds a derived DATASET before training from a recipe (joins, group_by, expressions). Autofe builds TRAINING-TIME steps: fitted on the training split of every fold and replayed at predict time. The two are complementary; autofe never writes a dataset. (Group statistics here are fitted per fold; dataprep's group_by is whole-table and carries its own `leak_target_aggregate` warnings.)

What the engine already had: `date_extraction` (consumes a date column), `cyclical_encoding`, `frequency_encoding` (replaces a column in place), `target_encoding`, imputation, scalers, `pca`. None of them ADDS a column and keeps its inputs, none combines two columns, none measures a gain. That is the new part.

## 2. Engine (`pycaret/steps/autofe.py`, `pycaret/steps/autofe_search.py`)
New registered steps (all fitted in `fit`, deterministic, keep the input columns and add new ones; `added_columns(columns, params)` lets `simulate_schema` know the new names so later steps can use them):
| step id | category | columns | adds | ONNX |
|---|---|---|---|---|
| `date_features` | datetime | date column(s) | parts (year, month, day, dayofweek, hour, is_weekend), optional sin/cos of month/dayofweek/hour, optional `days_since_latest` (days before the latest date seen in training) | yes, except `days_since_latest` |
| `numeric_combination` | feature_interaction (across columns) | 2+ numeric | per pair: `a_div_b` (0 divisor -> missing), `a_minus_b`, `a_times_b` (`op` param) | yes |
| `group_statistics` | feature_interaction | 1 category + 1+ numeric | `num_mean_by_cat` (mean of the training rows of each category; unseen category -> overall mean), or `cat_count` | yes |
| `missing_indicator` | feature_engineering | any | `c_was_missing` 0/1 | yes |
| `text_statistics` | feature_engineering | text | `t_chars`, `t_words` | no (marked) |
Frequency encoding of a high-cardinality category reuses the existing `frequency_encoding` step (in place), so the candidate is just a step spec.

Candidates (`propose_candidates(df, target, task, caps)`): deterministic order, bounded by `max_candidates`. A scout slice (25 % of the sample, seeded) ranks numeric columns by mutual information with the target and picks top-k (6) for pair features; the CV evaluation uses the other 75 %, so the ranking cannot inflate the measured gain. Kinds: date parts (+cyclical, +days since latest) per date column; ratio and difference for the top pairs; group mean by each low-cardinality category x top numerics; frequency encoding of categories with 8+ values; text length/words; missing indicators for columns with 2 %..95 % missing. A candidate = `{id, kind, title, columns, steps:[step spec], onnx:{supported, reason}, new_columns}`.

Evaluation (`evaluate_candidates`): baseline = current pipeline steps (optional `existing_steps`) + auto-prep + a small fast model (HistGradientBoosting, 60 iterations, handles missing values) in 3-fold (stratified for classification) CV on the sample; then each candidate alone added to the baseline on the SAME folds. Score: higher is better (binary: ROC AUC; multiclass: macro F1; regression: R2). Per candidate: mean gain, per-fold gains, verdict `helps` (mean gain > max(0.002, 0.5 x fold std) and at least 2 of 3 folds better) / `neutral` / `hurts`, `skipped` (time budget) or `failed` (code). A final run with all `helps` candidates together reports the combined gain (redundant features show up there). The explanation is a code + params (`gain_helps`, `gain_neutral`, `gain_hurts`, `skipped_budget`...), localised in the web (en+es); an English sentence is returned too for API clients and agents. Everything is fitted inside the folds because the candidate is a pipeline step: the transforms learn only from the training part of each fold.

Caps (`AutoFeLimits`): `sample_rows` (default 20 000), `max_candidates` (30, hard 60), `time_budget_seconds` (120, hard 600), `max_columns` (200), `max_cells` (4 M, a memory proxy), min rows 100. Cooperative: `checkpoint()` between candidates and folds raises on cancel; the budget is checked before each candidate. Candidates are evaluated in rank order so a short budget still covers the most promising.

## 3. API (`api/autofe.py`, service in `pycaret_server/autofe/`)
Data model: `Job(kind="autofe", max_attempts=1, payload={project_id, workspace_id, data_source_id, target, task, request, progress, result})`. No table. Cancel = `Job.status='cancelled'` (the worker settle already respects it); the job reads the status between candidates.
- `GET /autofe/limits`: defaults, hard caps, candidate kinds (id, onnx support). Auth required.
- `POST /projects/{project_id}/autofe-jobs` (editor+; demo: 403 `demo_restricted`; rate limited per user; plan: `check_trial_dispatch` for one slot, `check_storage_left`, time budget clamped to the plan's `max_trial_seconds`; one active job per workspace, else 409 `autofe_already_running`): body `{data_source_id, target, task?, existing_steps?, sample_rows?, max_candidates?, time_budget_seconds?, kinds?}`. 202 with the job.
- `GET /projects/{project_id}/autofe-jobs` (viewer+), `GET /autofe-jobs/{id}` (status queued|running|succeeded|failed|cancelled, progress `{done,total,phase}`, baseline, candidates with gains, combined gain, limits applied), `POST /autofe-jobs/{id}/cancel` (editor+), `POST /autofe-jobs/{id}/keep` `{candidate_ids, existing_step_ids}` (editor+): returns `steps` ready to append (ids made unique, validated against the dataset columns with `simulate_schema`); nothing is saved - the Studio saves with its own Save so versioning/undo behave as usual.
- Codes (en+es): `autofe_already_running`, `autofe_too_few_rows`, `autofe_target_missing`, `autofe_task_unsupported` (time series / unsupervised), `autofe_job_not_found`, `autofe_not_finished`, `autofe_unknown_candidate`, `autofe_too_big`, `autofe_failed`.
- Execution: Redis queue when `runs_backend=redis` (worker handler `autofe`), else one in-process thread pool (2), same as batch predictions.

## 4. Export
`ONNX_SUPPORT` per step type in the engine; the exporter gets handlers for the supported ones (NaN-able double tensors like the existing date handler). `text_statistics` and `days_since_latest` are not exportable: the candidate card says so ("Works in the app and API, not in a downloaded ONNX model"), and keeping one is allowed (the export refuses with the existing `onnx_step_unsupported` code and a clear step name).

## 5. UI
Studio, Columns stage, under the board: card "Suggest new columns" with a HelpTip. Button "Look for new columns" (budget in an Advanced fold: rows, candidates, seconds), progress bar from `progress` + "Stop". Result: baseline score line, list of candidates (checkbox, title, kind chip, gain with sign and colour + verdict word, plain explanation, ONNX note with HelpTip), "Keep N" appends the steps to the editor (undo works), the board shows them as operations on the source columns and the step list shows the steps. Viewer/demo: read-only with a reason. 375 px: one column list. en + es.

## 6. Open questions
- A final retrain with the kept features is the user's normal Train; combined gain is estimated, not guaranteed.
- No time-series (the forecasting pipeline has its own feature handling) and no unsupervised tasks.
- Feature relevance uses mutual information on a 25 % scout slice; no interaction search beyond pairs.
