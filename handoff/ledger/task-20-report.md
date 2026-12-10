# Task 20 report - baseline trial

Branch feat/studio-v2-t20, one commit.

## Approach
- Engine registry already has `dummy` (DummyClassifier/DummyRegressor containers), so no engine change. The baseline is a normal Trial (name "baseline", model_id "dummy", kind compare) with job plan_params `{"strategy": "most_frequent"}` (classification) / `{"strategy": "mean"}` (regression), which override the container default ("prior") via create_model's estimator kwargs. Same create path as every other trial.
- Added only in `_spawn_trials` for kind == "compare" and task classification/regression (so also model_selection.models runs; not create/search/clustering/anomaly/time series).
- `Trial.is_baseline` (bool, server_default 0) + migration 7c3e9a5d2b84 (down_revision a8b9c0d1e2f3). Exposed as `is_baseline` in runs/trials API serialisers; job payload also carries it.
- Orchestrator finalise (minimal edit): leaderboard rows keep the baseline (with `"Baseline": True`); ranks/is_best assigned only over non-baseline rows, matched by trial identity rather than model_id (so a user-selected "dummy" doesn't collide). Baseline rank stays None; list_trials no longer fabricates a rank for it.
- Promote: trial promote returns 400 for baseline; run-level promote uses is_best, so it already excludes it.
- Existing test test_execute_gives_each_trial_only_its_own_params updated to ignore baseline.

## Compare-only knob fix (separate item)
create_model forwards unknown kwargs to the estimator, so `sort` etc. would TypeError. `_COMPARE_ONLY_KEYS` in dispatch.py now strips include/exclude(_models), n_select, queue, model_params, sort, optimize, turbo, errors, budget_time, parallel from per-trial plan_params; fold/cross_validation/fit_kwargs/round kept. Full plan_params stay on Run.snapshot. Test: compare run with sort/optimize -> job payloads lack them, trials succeed, snapshot retains sort.

## Tests
tests/test_baseline_trial.py (5) + test_pipeline_specs_models.py: 32 passed; knob test + single-run test re-run after final change: pass. Ruff clean on touched files (a pre-existing I001 in test_pipeline_specs_models.py:157 left untouched).

## Release-notes text
Every classification/regression comparison now includes a "baseline" model (always guesses the majority class / the mean) so you can see how much your models beat guessing. It appears in leaderboards but is never picked as best or promotable.

## Fix round 1

FIX_BASE 8d2f36ac. Commit: c4ea26f0 (resumed from the previous implementer's uncommitted WIP; kept the parts that were right and finished the rest).

### Finding 1: artifact collision (fixed)
- `execute_trial_job` saves the baseline under `runs/<run>/trials/baseline.pkl` (user-picked `dummy` stays `dummy.pkl`).
- `download_trial` serves the baseline as `baseline.pkl` (docstring updated).

### Finding 2: baseline read as best (fixed)
- New `pycaret_server/runs/leaderboard.py`: `is_baseline_row`, `best_leaderboard_row` (first non-baseline row; None for non-list or baseline-only), `split_baseline` (ranked rows + baseline row).
- Updated readers: `orchestrator._summarise_metrics` (`best`); the `run_explanation` and `deployment_risk_review` prompts (`leaderboard` = ranked rows only, plus `best_model` and a separate `baseline`; the system prompt says the baseline is a reference that never wins); the git exporter (`run.yaml` gets `best_model` via the helper, `trial.yaml` gets `is_baseline`).
- Grep sweep over services/api (`leaderboard[0]`, `rows[0]`, `[0]`, `best`, `is_best`, `rank`): no other row-0-as-best reader. `lb_records[0]` in execute_trial_job is the single-row create_model output. `plans.py lb.iloc[0]` is the engine's search leaderboard, which has no baseline. Deployments and run promote use `is_best`, which the baseline never gets. `list_trials` orders by rank with nulls last and does not fabricate a rank for the baseline.

### Other WIP kept
- Search trials now strip the same `_COMPARE_ONLY_KEYS` as compare trials (they also go through create_model).
- `Trial.is_baseline` server_default is now `sa.false()`, matching the migration.

### Tests (focused, one file at a time; machine low on memory)
- `test_baseline_trial.py`: 14 tests, all passed across three invocations: 6 unit (helpers, summary, both LLM prompts, git exporter, supervised-only), 1 e2e `test_explicit_dummy_and_baseline_have_distinct_artifacts` (include dummy+lr: 2 dummy trials with distinct stored paths whose bytes match their own sha256; `baseline.pkl` vs `dummy.pkl`; download filenames; ranks [1,2] only on non-baseline; leaderboard best is not the baseline), and 7 e2e pre-existing/WIP.
- `test_session19.py` (LLM consultations): 9 passed.
- `test_session24.py -k search_plan`: 1 passed.
- Ruff check + format clean on all touched files.

### Open / concerns
- The e2e run of test_baseline_trial.py reported all 7 tests PASSED but the pytest process then did not exit (hung at interpreter teardown with 0 CPU until a 30-min `timeout` killed it, exit 124). An earlier full-file run hung the same way. It looks like a non-daemon in-process orchestrator thread at shutdown. It is probably pre-existing, but I did not verify that against the base.
- Importing `pycaret_server.runs.dispatch` before `pycaret_server.api.runs` raises a circular ImportError. This is pre-existing; the new unit test works around it.
- Search trials sharing a model_id across variants (`variant-0-lr`, `variant-1-lr`) still collide on `trials/lr.pkl`. This is pre-existing and outside this finding.
- Trial-based runs never set `Run.metrics_summary` (only the legacy single-job path does). This is unchanged, so `run.yaml` `metrics_summary` stays empty for them, and the git export's `best_model` key covers that gap.
