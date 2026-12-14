# BF3 report (branch feat/studio-v2-bf3)

Commits: 873785dd (validation, preflight, metric sanity), 9c8ef827 (text step tolerates NaN / non-string), plus final commit (see git log) coding target-column steps, no-features, and data-dependent step failures.

## Fixes
- check_step_specs: structure + ParameterCard validation, coded 422s (en/es errors).
- preflight_supervised: inf -> NaN, target-row drops, single-value target, tiny n, class too small, fold capping; new data_no_features and step_column_is_target.
- runtime_step_error (step_errors.py): codes step_variance_removed_all, step_boxcox_needs_positive, step_fill_value_type, step_cast_needs_complete_values for failed trials.
- sanitize_metrics after training.

## Fixture before -> after (replayed one at a time)
Now HANDLED/OK: rc04 OK, 09, 16, 20, 21, 25, 28, 33, 36, 37, 40, 44, 47, 48, 49, 50, 62-66, 68-79, 87.
Out of scope still CRASH: rc10, rc67 (impute mean/median on categorical; BF1 dtype gate), rc45 (int cast of text; BF1), rc60 (power transformer all-null; BF1), rc27, rc29 (NaN at predict; BF2).
(rc25, 28, 33, 65, 68, 76 were CRASH before the final commit.)

## Tests
- engine test_step_validation.py: 13 passed. API test_preflight + test_step_spec_validation_api: passed (30 passed incl. error-codes subset).
- test_error_codes.py: 3 failures, all pre-existing `payment_provider_not_enabled` missing string (not BF3).
- ruff: touched files clean; one pre-existing import-order error in google_auth.py. Web typecheck/vitest not run (only errors.json added keys, valid JSON).

## Leftovers
BF1/BF2 items above; BF4 untouched. Not pushed.


## Fix round 1

Merged `feat/studio-v2` (BF4 + BF1) into `feat/studio-v2-bf3` and reconciled the coded-error design so only BF4's mechanism remains.

- `StepValidationError` now has BF4's signature `(step_id, message, *, code=None, **params)` with `step_id` always in `params`. It lives in `pycaret/steps/validation.py` (compiler imports and re-exports it, avoiding a cycle); `StepDtypeError` (BF1) subclasses it. Pickle-safe via a `__reduce__` that restores fields without looking like a raise site to the code scan.
- BF3's `coded()` helper is gone; every raise is a literal `StepValidationError(..., code="...", **params)` so `test_error_codes.py` sees them (explicit params, no `**base`).
- `api/step_errors.py` (`step_api_error`) deleted. HTTP and `/validate` use BF4's `_step_error` (`coded_params`), `check_spec_steps` kept in `pipeline_specs.py`.
- Runtime step failures: new `runs/step_failures.py::coded_step_failure` turns known sklearn `ValueError`s into coded `StepValidationError`s; the orchestrator stores them via `coded_params` into `params._error` (BF4's path, merged with the trial's params). `_failure_values` removed. BF1's `error_code/error_params` serialisation reads that same record.
- Code rename: BF3's "params must be an object" is now `step_params_not_object` (`step_id`, `step_type`); `step_params_invalid` stays BF4's (`step_id`, `reason`). en/es errors.json merged key-wise, no duplicates, placeholders match raise-site params.
- Web: kept BF1's server-coded trial errors (`FailureNote`, `error_code`), dropped BF3's client `trialErrorText`; kept `trialNotes` and `validationErrorText`.
- Tests: text-step tests adapted to BF1's kind filter (the old data was no longer read as text); preflight test uses `coded_step_failure`.

Verification: engine test_step_validation 13 passed; API test_preflight + test_step_spec_validation_api 26 passed; test_error_codes 7 passed (payment_provider_not_enabled now present); test_pipeline_specs_api 12 passed; web `tsc --noEmit` clean; ruff clean on touched Python.
