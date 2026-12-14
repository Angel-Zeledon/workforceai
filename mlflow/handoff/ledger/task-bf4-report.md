# BF4 report (branch feat/studio-v2-bf4, worktree sv2-bf4)

Resumed after the implementer was killed. Nothing reset or discarded; the ~27 uncommitted files were reviewed and committed in three logical commits. Not pushed or merged.

## Fixes
- Committed earlier (699a34e2): fold-group column ignored at predict; label new rows for sc/hclust/dbscan/optics; mlp tune.
- Coded errors: `PyCaretError` now carries `code` + `params`. Handled failures in group_cv, unsupervised, experiment, steps/compiler, time series, ensembles and pipeline-specs raise with a stable code. The API forwards them as `{detail, code, params}` through `errors.from_exception` / `coded_params`, with `invalid_request` as fallback for exceptions with no code.
- en/es `errors` catalogue: about 59 new strings per language. Added the missing `payment_provider_not_enabled` string (gap left by the ONVO merge; it was failing test_error_codes at the base).
- test_error_codes now also scans coded engine/domain raises (`scan_coded_raises`), so each code needs an en and es string with matching placeholders.
- Web: errors.ts, types.ts, useRunProgress, PipelineStudio and RunResults show coded run/trial errors localized.

## Commits
- 699a34e2 (earlier) engine predict/cluster/mlp fixes
- 3f0f90ca engine coded errors
- f4d6d36b API forwarding and codes, test scan
- be58c9cb web + en/es strings (includes payment_provider_not_enabled)

## Tests (all green)
- test_error_codes.py: 7 passed
- test_ensembles_validation, test_ensembles_api, test_pipeline_specs_api: 37 passed
- test_runs.py: 7 passed
- engine test_fold_groups, test_pipeline_compiler, test_steps_time_series: 56 passed
- vitest errors.test, useRunProgress.test, RunResults.test: 28 passed
- ruff on touched Python: clean. tsc: clean.
- eslint: 2 errors in errors.ts line 80 (`_c`, `_m` unused). They exist at HEAD, not introduced here.

## Bugbash (cvgroups + ensembles, partial: killed at 560 s, 94 of 109 combos)
- cvgroups: HANDLED 58, OK 10, HANG 1 (`cv-cla-groupkfold-cat_low`, over 120 s; not investigated, possibly just slow). Baseline was 0 OK / 59 HANDLED / 10 CRASH, so the 10 cvgroups CRASHes are now OK.
- ensembles: 24 CRASH, all sklearn `_assert_all_finite` (NaN input). That is BF2 territory (NaN/imputer), not fixed here. Baseline was 0 OK / 8 HANDLED / 32 CRASH.
- The harness `has_code` flag is never set to True (harness.py always leaves it False), so the "0 of 229 carry a code" count cannot be re-measured from the JSONL. Code coverage is verified by the catalogue scan test instead.
- tuning, ts_steps and the other groups were not re-run (memory/time).

## Leftovers
- Re-run tuning, ts_steps, steps_cls and the other groups with the harness fixed to compute `has_code`.
- Look at the groupkfold-cat_low hang.
- Ensemble NaN crashes depend on BF2.
- Merge-conflict hotspots with BF2/BF3: errors.json (en/es), core/errors.py, experiment.py, compiler.py, runs.py. The errors.json blocks are alphabetical, so conflicts should be simple to resolve.

## Fix round 1

Branch feat/studio-v2-bf4; commits 81bf663a (merge 1 + fixes) and 3a17ca56 (merge 2).

Merges (feat/studio-v2 twice, POL-C2 then BF1/POL-A2b/NAVFINAL):
- Trial failure codes: one `error_code`/`error_params` pair. `_trial_failure_fields` (api/runs.py) prefers the engine code recorded in `params["_error"]`, else falls back to POL-C2's `failure_codes` classification of the stored text. FailureNote shows `runs:failure.*` when known, else an engine code from `errors:codes.*` (raw text under technical details); new test.
- Ensemble request errors: kept POL-C2's mechanism (`reason_code`); dropped BF4's duplicate `ensemble_*` strings. Ensemble job failure now also records coded `_error`.
- Step dtype errors (BF1 vs BF4): `StepDtypeError` now goes through the single `code`/`params` mechanism (code `step_step_id_cannot_run_on_column`, BF1's tests/strings kept; BF4's duplicate `step_dtype_mismatch` string removed). Scanner (`_error_codes.py`) recognises `Base.__init__(self, ...)` coded calls.
- errors.json merged key-wise, no duplicates; added missing `cannot_demote_yourself` en/es (pre-existing gap on integration that failed test_error_codes).

Review fixes:
1. Types: ProgressTrial/ResultTrial carry error_code/error_params; typecheck clean.
2. core/inductive.py: DBSCAN = nearest core sample within eps else -1; OPTICS = nearest clustered training row within its `core_distances_` (capped at max_eps) else -1; sc/hclust stay 1-NN. Documented. Test: (100,100) and (2.5,2.5) -> -1; training rows keep labels.
3. Orchestrator (and ensemble job) merge `_error` into existing params. Test `test_coded_failure_keeps_the_ensemble_record`.
4. ruff format applied to _error_codes.py.

Verification: engine bf4+fold_groups+session28_unsupervised 59 passed; test_pipeline_compiler 11 passed; test_error_codes+test_failure_codes+test_pipeline_specs_step_dtypes 22 passed (after final merge: error_codes+step_dtypes 11 passed); test_ensembles_api 11 passed; test_runs 7 passed; vitest RunResults/useRunProgress/FailureNote/errors 31 passed; typecheck clean; ruff check/format clean on touched files. `npm run lint`: 0 errors, 4 pre-existing react-refresh warnings in untouched files (ExperimentTemplates, UseCaseTemplates, Webhooks...) trip max-warnings 0; ruff reports pre-existing issues only in untouched files (google_auth, normalize, predict_cors, academy migration).
