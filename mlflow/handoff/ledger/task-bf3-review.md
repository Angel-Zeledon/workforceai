# BF3 review (feat/studio-v2-bf3, 873785dd 9c8ef827 b17382e4)

### Spec Compliance
- Spec compliant on the BF3 scope: step structure/param 422s (validation.py, step_errors.py), data preflight (preflight.py), metric sanity before/after training (sanitize_metrics, orchestrator), runtime step failures coded (runtime_step_error, _failure_values).
- Cannot verify from diff: the fixture replay claims (bugbash harness not re-run); web typecheck/vitest/lint not run by the implementer (only JSON keys and 3 small TSX edits).

### Checks run
- engine test_step_validation.py: 13 passed. API test_preflight + test_step_spec_validation_api: 26 passed.
- test_error_codes.py: 3 failed, 4 passed; the only missing string is payment_provider_not_enabled (en and es). The placeholder test aborts at that KeyError, so I re-checked it by hand: all 39 new step_/data_/trial_metrics codes exist in en and es with placeholders that are a subset of the raise-site params, and en/es placeholders match, notes included.
- Backwards compat: every registered step type (30) with its card defaults passes check_step_specs, except pca default n_components=2 on a single column (correctly rejected). Disabled steps skip param checks.
- Merge: vs feat/studio-v2 only errors.json (en/es) conflicts, additive. vs bf4 conflicts in compiler.py, pipeline_specs.py, schemas.py, orchestrator.py, errors.json, RunResults.tsx. vs bf1 conflicts in compiler.py, pipeline_specs.py, schemas.py, errors.ts, errors.json.

### Strengths
- Pure, dataset-free validator driven by ParameterCard bounds; pickle-safe error; literal ApiError per code so the code scan works; preflight repairs with notes instead of refusing where safe; thresholds are modest (MIN_ROWS=10, n_train>=4; folds capped rather than rejected; train_size/fold edge values tolerated).

### Issues
#### Critical (Must Fix)
None.
#### Important (Should Fix)
1. Parallel coded-error mechanism / code collision with BF4. BF3 moves StepValidationError into steps/validation.py with `params=` dict keyword and a custom `coded()` helper; BF4 keeps it in compiler.py with `**params` keywords and adds `coded_params()/from_exception()` in pycaret_server/errors.py, and `_step_error` uses them. BF3's step_errors.py `step_api_error` is a second mapper. Worse, both define code `step_params_invalid` with different meaning and params: BF3 (validation.py "params must be an object", params step_id/step_type, string "the parameters must be an object of values") vs BF4 (validator message, params step_id/reason, string "Step {{step_id}}: {{reason}}"). Merging yields one key with one string and two raise sites: the error-code test would fail on placeholders or the text would be wrong. Fix: rename BF3's code (e.g. step_params_not_object), adopt BF4's StepValidationError signature (`code=`, `**params`) and have step_api_error read `coded_params(e)` for the generic path (keeping explicit literal ApiError calls only where the scan needs them); do this on whichever branch merges second and resolve compiler.py once.
#### Minor (Nice to Have)
2. validation.py: check_step_specs runs at the top of simulate_schema/split_time_series_steps, so a disabled step with an unknown type, bad `columns`, or a duplicate id is now rejected (previously skipped). Rare, but a saved spec could break; consider skipping structure checks other than id/type for disabled steps, or accept and note it.
3. Numeric strings for INT/FLOAT params (e.g. "5") are now rejected; build() used int(...) so they used to work. UI sends numbers, so low risk.
4. step_column_is_target is raised only in the worker (preflight), not on save/validate; the user hears it at run time as a failed trial.
5. test_step_validation.py::test_empty_vocabulary_is_coded_at_fit builds a pipe and df that are overwritten (dead lines and a stale comment).
6. step_errors.py: long if-chain duplicating one pattern 13 times; a table of (code, param names) would be shorter (but literal codes are needed by the scan, so acceptable).
7. _failure_values imports inside the function; hoist if no cycle.

### Assessment
**Task quality:** Needs fixes (integration only)
**Reasoning:** Behaviour, tests and strings are sound and backwards-compatible in practice, but the new step_errors/StepValidationError design duplicates BF4's coded-error mechanism and reuses the step_params_invalid code with conflicting params, so it must be reconciled before merge.

CHANGES
1. Reconcile with BF4: rename BF3's step_params_invalid, use BF4's StepValidationError(code=, **params) signature and coded_params in step_api_error; resolve compiler.py/pipeline_specs.py/schemas.py/orchestrator.py conflicts once, then rerun test_error_codes.py (only payment_provider_not_enabled may remain).

---
# Re-review (fix round 1, f940c8b6)

Checks: test_error_codes.py 7 passed (payment string now present on the base); test_step_spec_validation_api.py 11 passed (warnings only). Not re-run (memory): engine test_step_validation, test_preflight. `git merge-tree --write-tree feat/studio-v2 HEAD` is clean (returns a tree, no conflicts, including POL-C1).

1. Must-fix resolved. One mechanism: StepValidationError (now in validation.py, re-exported from compiler.py) has BF4's signature `(step_id, message, *, code=None, **params)` with `params = {"step_id", ...}`; routes use BF4's `_step_error`/`coded_params`; step_errors.py is deleted (only a stale .pyc remains, untracked); runtime failures go through `runs/step_failures.coded_step_failure` into the worker's existing `coded_params(exc)` branch. `step_params_invalid` stays BF4's ("{{reason}}"), BF3's is `step_params_not_object` with its own en string; error-code test passes, so placeholders/params match.
2. Merge correctness. compiler.py keeps BF1's AutoFeaturePrep/KindFilter/dtype checks and BF4's StepDtypeError (still a StepValidationError subclass with its own code `step_step_id_cannot_run_on_column`; calls StepValidationError.__init__ explicitly, so subclassing is fine). check_step_specs runs first in simulate_schema; no BF1/BF4 logic removed in the diff. orchestrator.py now uses coded_params(coded_step_failure(exc)) and the preflight/sanitize hooks; BF4's err-code merge into trial params preserved. Minor: `__reduce__` on the base rebuilds a plain StepValidationError, so a pickled StepDtypeError loses its subclass and extra attributes (before the merge it was not picklable at all, so no regression).
3. Text tests. Both changed data sets still reach the same code paths: "! ? ! ? !" x30 leaves an empty vocabulary while still being kind-inferred as text (BF1's kind filter would have dropped the old blank-string column before the adapter), and svd data has 34 distinct words vs 50 components (the old 4-row data hit the same error only by accident). Assertions unchanged (code, step_id, n_components). The NaN/number test is unchanged. Legitimate, not masking.
4. Merge-tree clean.

No new issues.

APPROVE
