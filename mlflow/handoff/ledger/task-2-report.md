# Task 2 report - per-algorithm hyperparameters in model selection

Worktree: .worktrees/sv2-t2, branch feat/studio-v2-t2.

## Implemented
- `services/api/pycaret_server/api/model_selection.py` (new): `validate_model_selection(task, selection)` and `run_plan_from_selection(selection)`.
  - `models: [{id, mode: auto|manual, params}]` non-empty is authoritative: plan=`compare`, `include` = ids in order, `plan_params["model_params"]` = manual entries only. Old shapes unchanged.
  - 422 (detail names model + parameter): unknown model id (checked for every entry, auto too), duplicate ids, bad mode, non-object params, unknown param name, enum value not in choices, int not an integer (bools rejected), float/numeric not a number (bools and NaN/inf rejected), bool not a bool. None is accepted when the card default is None. Min/max not enforced.
  - Deviation: a value equal (same type) to the card default is always accepted, because the catalogue has quirks like `max_features` typed float with default `"sqrt"`.
  - `unknown`/other kinds accept anything.
- `pipeline_specs.py`: validation on create, update (when model_selection supplied) and execute; execute uses `run_plan_from_selection`.
- `runs/dispatch.py` `_spawn_trials`: `model_params` added to stripped compare-only keys; each trial job payload `plan_params` gets only `model_params[t.model_id]`.
- Web: `ModelSelectionEntry`, `models?` on `ModelSelection`, `ModelParameterCard`, `family` + typed `hyperparameters` on `ModelCard`, `describeApi.model(task, id)`; fixed `ModelSelectionPanel.test.tsx` fixtures (added `family`).

## Tests
`services/api/tests/test_pipeline_specs_models.py`: old shapes, valid manual params (incl. out-of-range, None), 11 invalid cases on create, update 422/201, execute 422 (spec mutated in DB), end-to-end execute (rf manual n_estimators=50 + lr auto): job payloads carry `n_estimators` only for rf, no `model_params`/`include` leak, run succeeded, rf trial `params["n_estimators"] == 50`.
Results: pipeline-spec files (models/api/execute/model) 31 passed + 1 failure fixed afterwards (test used duplicate spec names -> experiment unique constraint; test-only bug, fixed with a counter; 15 param cases re-run green, the 3 remaining tests were green in the earlier run). Ruff check + format clean on touched Python. Web typecheck clean; lint see commit status.
Full server suite NOT run, per controller ruling (machine saturated); runs at the end on the integrated branch. Dispatch/runs tests (`test_runs.py`) not re-run separately for the same reason; the end-to-end execute test exercises the changed dispatch path.

## Release notes entry
`ADDED` - Pipeline model selection accepts `models: [{id, mode: "auto"|"manual", params}]`; manual entries' hyperparameters are validated against the engine catalogue (422 naming model and parameter) at spec create/update/execute, and each algorithm's trial trains with exactly its own parameters (`plan_params.model_params` is split per trial in `dispatch_run`). Web types: `ModelSelectionEntry`, `ModelCard.family`, `describeApi.model`.
`TESTS` - `test_pipeline_specs_models.py` covers validation and end-to-end per-trial params.

## Re-run requested by controller (update, execute 422, end-to-end, test_runs.py)
Command: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_models.py services/api/tests/test_runs.py -q -p no:cacheprovider -k "update or execute or test_runs or runs"`
Output: `9 passed, 15 deselected, 31 warnings in 350.61s` (3 new tests + 6 test_runs).

## Fix round 1
Changes:
1. `packages/engine/pycaret/api/catalogue.py`: new `_default_contradicts_kind`; when a default's type contradicts the search-space kind (str default with numeric kind; numeric default with all-string enum choices and vice versa) the card kind becomes `unknown` (min/max/choices kept as hints). rf `max_features` is now `unknown`. Test: `test_default_contradicting_search_space_becomes_unknown`.
2. Tests for auto-entry unknown id and duplicate ids (422), plus `"sqrt"`/`"log2"`/0.5/None accepted for rf max_features, plus a unit test pinning the default-equality shortcut.
3. ENUM membership is type-aware (`_same_value`: True != 1, 1 == 1.0). Fixed an operator-precedence slip in my first draft before running.
4. `params` validated on the raw value: `[]`, `0`, `""` -> 422 (only missing/None means empty).
5. `models` branch of `run_plan_from_selection` drops stale `include`, `include_models`, `exclude`, `exclude_models`. Unit test added.
6. `apps/web/package-lock.json` reverted to 78bb800a.
7. `types.ts`: `ModelSelectionEntry` moved above the `ModelSelection` doc comment.

Command: `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_models.py services/api/tests/test_pipeline_specs_api.py services/api/tests/test_pipeline_specs_execute.py services/api/tests/test_pipeline_specs_model.py services/api/tests/test_runs.py packages/engine/tests/test_catalogue.py -q -p no:cacheprovider`
Output: `2 failed, 55 passed, 152 warnings in 517.98s (0:08:37)`. The end-to-end `test_execute_gives_each_trial_only_its_own_params` (rf `n_estimators == 50`) is among the passes.
Failures (both environmental, in Task 1's `test_catalogue_non_empty_with_family`, unrelated to this change): `[time_series]` -> `ModuleNotFoundError: No module named 'sktime'`; `[anomaly]` -> empty catalogue. This worktree venv was synced without `--all-extras` (optional engine deps missing). The new rf/max_features engine test passed.
Ruff check + format clean on touched Python. Web typecheck/lint: see below.
Web: `npm run typecheck` exit 0, `npm run lint` exit 0 (after fix round).
