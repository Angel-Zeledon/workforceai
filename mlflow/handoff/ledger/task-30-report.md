# Task 30 report: Bayesian / Optuna tuning

Branch feat/studio-v2-t30 (base 3da21ae8).

Commits: 2df96698 build (extra + lock), b64025b4 engine, c1d9cd86 api, 2fccdb73 test fix, 640071e3 web, aef1cbc7 docs.

Deps: engine extra `tuning = ["optuna>=4.0; python_version >= '3.11'"]` (also in `full`); server extra `tuning = ["pycaret[tuning]"]`. `uv lock` added only optuna 5.0.0 + colorlog. ADR at top of DECISIONS.md; one ADDED line in the Studio v2 release-notes block.

Engine: the brief's `tune_model(search_library="optuna")` did not exist (dropped in session 25), so it is new. `pycaret/core/optuna_search.py`: lazy optuna import (ImportError names the extra), search space from tune_grid (categorical) overridden by tune_distribution, ask-and-tell with seeded TPESampler, sklearn `cross_validate` per candidate, failed/non-finite candidates marked "fail". `tune_model(search_algorithm="optuna", n_iter=budget, timeout=s)`. The first trial always runs, and the timeout is checked before each later one. Returns `OptunaSearch` (sklearn-like attrs + study, history, stopped_by_timeout).

API: tuning_limits gains trials 1..200 (default 20) and timeout 10..3600 s (default 600). Validation covers n_trials/timeout and returns a 422 naming `pycaret-server[tuning]` when optuna is missing. `GET /describe/models/{id}` returns `tuning_methods`. The worker passes the budget/timeout and stores `_tuning` {n_trials, timeout, trials_run, stopped_by_timeout} plus `_cv_history` with per-trial `state`. Non-finite scores are stored as null. The baseline is still never tuned (tested).

Web: "Bayesian" option, with Trials and Timeout (s) inputs and "?" tooltips (what/range/effect). It is disabled with a reason when the server lacks optuna. Constants mirror the server. TrialDetail shows the history for in-run tuned trials (`_tuning`): it previously showed only for follow-on "tuned" trials. Bayesian runs get a "Trial" axis, a summary from the stored data (failed trials are counted), and the empty state reads "No optimisation history was recorded for this trial." The Algorithms-step change is limited to one prop on AlgorithmCard and AlgorithmTuning.tsx.

Fix: `test_tuning_with_no_search_space_is_not_recorded_as_tuned` (T17) was already failing on base. Since T20 it got 2 trials and `.one()` failed. It now filters out the baseline.

Tests: engine test_task30_optuna_tune 5 passed, test_task17_tune_search 4 passed; API test_task30_optuna_tuning 10 passed, test_pipeline_specs_models 41 passed (after fix); web tsc clean, eslint clean on touched files, vitest AlgorithmTuning (5), TrialDetail.tuneHistory (3), AlgorithmsStep (24) passed. Full suites and `npm run build` not run (low memory).

Concerns: if a saved spec has Bayesian tuning and the server lacks optuna, the option shows as selected but disabled, and Train returns the 422. It is not auto-reset because availability is unknown until the card loads.

## Fix round 1

Commits: da309051 engine, 3efb99be api, 4a38347b web, 8baba434 docs.

1. Dark mode: the tuning-history chart reads the theme from `useUIPrefs` + `resolveTheme`. The other Studio charts hardcode light colours, so there was no helper to reuse. Dark mode uses zinc-700 grid and zinc-400 text; light mode is unchanged. Web test added.
2. `run_optuna_search` saves `optuna.logging.get_verbosity()` and restores it in `finally`. Test added.
3. Engine tests: the same session_id gives identical best params, per-trial params and scores. A candidate whose fit raises is recorded with state "fail" and null mean/std, matches the study's FAIL trials, and is never best. When every candidate fails, the search raises a clear RuntimeError. The `tune_model` docstring now notes that failed candidates are FAIL (not 0.0 as in random/grid).
4. `optuna_available` and `OPTUNA_MISSING` moved to `tuning_limits.py` (importing them from `model_selection` into the orchestrator was circular). Before any training, the trial worker fails an optuna trial with the same message as the 422. API test: the spec is saved with optuna, the worker lacks it, so only that trial fails and lr and the baseline succeed.
5. Added a soft-timeout limitation line to the new ADR only.

Tests: engine test_task30_optuna_tune 9 passed; API test_task30_optuna_tuning 11 passed; web TrialDetail.tuneHistory 4 passed; tsc and eslint clean. test_pipeline_specs_models 41 passed.
