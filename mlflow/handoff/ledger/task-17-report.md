# Task 17 report: tuning choice per algorithm

Branch feat/studio-v2-t17.

Engine: tune_model gains search_algorithm ("random"|"grid"; GridSearchCV mirrors time-series dispatch), fixed_params (excluded from the space), max_grid_size=500 (ValueError above). Random search now samples tune_distribution via scipy (uniform/loguniform/randint/log-int) with tune_grid fallback; best_params converted to plain Python. catalogue.tuning_space(task, id, fixed) added.

API: models[].tuning {method none|random|grid, n_iter 1..200 (default 10), folds 2..10 (default 5)} validated (422): bad values, non classification/regression, no search space left after manual params, grid > 500 combinations (decision: 422, not silent fallback). run_plan_from_selection emits plan_params.model_tuning; dispatch strips it and puts tuning + fixed_params on only that model's trial job (never baseline). Worker runs tune_model after create_model; trial.params gets _tuning {method, folds, n_iter, fixed_params, best_params}, plus _best_params/_cv_history so the existing Trial detail "Tuning history" panel shows it. Trial metrics are the tuned CV Mean. No new column, no migration.

Web: AlgorithmTuning row in AlgorithmCard (SegmentedControl None/Random/Grid, Iterations, CV folds, InfoTooltip); disabled with reason when task unsupported, no "Search space" params, or all fixed manually. Card now fetches its catalogue card whenever open (needed to know the search space). Payload omits tuning when None.

Follow-ups: method label on RunResults/TrialDetail rows not added (TrialDetail already shows best params/history; left untouched for the 40b density pass). Release-notes text: "ADDED: per-algorithm tuning (random/grid search, iterations, CV folds) on the Algorithms step; random search now samples continuous ranges."

Tests: engine test_task17_tune_search + test_session25_tune 13 passed; API test_pipeline_specs_models (incl. e2e tuned run) and test_runs pass; web typecheck/lint/302 tests/build pass.

## Fix round 1

1. Hidden tuning: AlgorithmCard drops `entry.tuning` (effect) whenever the tuning row is disabled, so state, display and payload agree. Test: choose Random, then set the only searchable param manually -> row shows None, payload has no tuning.
2. Empty search space: worker checks `tune_result.search is None`; the trial is not recorded as tuned (no `_tuning`), `params._tuning_skipped = "no search space"` instead. Test with a stubbed tune_model.
3. Sampling test now draws seeded samples and asserts bounds (float, log-uniform, int with both endpoints reachable, log-int range/dtype, categorical, grid fallback).
4. Catalogue-card fetch failure disables the row with "Couldn't load this algorithm's parameters."; tests for that and for one fetch per selected card / none when nothing selected / no refetch on collapse-expand.
5. Limits: server `pycaret_server/tuning_limits.py` (validation, defaults, bounds, grid cap; worker passes max_grid_size); web constants exported from AlgorithmTuning.tsx (tooltip and inputs use them). Engine default 500 kept, commented as mirrored.

Tests: web AlgorithmsStep 24 pass, typecheck and lint clean; engine sampling/space tests pass; API tuning/e2e 13 pass; ruff clean on touched files.
