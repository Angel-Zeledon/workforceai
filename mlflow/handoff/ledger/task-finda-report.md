# FINDINGS-A report (branch feat/studio-v2-finda)

Import proof (exact env of every test run: cwd = sv2-finda, PYTHONPATH = sv2-finda\services\api;sv2-finda\packages\engine, python from sv2-bf2\.venv):
pycaret -> sv2-finda\packages\engine\pycaret, pycaret_server -> sv2-finda\services\api\pycaret_server.

Commits: 620da784 (1), ad7523cb (2), 3266de65 (6), ecc122af (3 + 5 engine files, mixed by mistake), 2b70b5c4 (4).
Note: the profile wrapper for item 4 lives in data_sources.py inside 620da784, so that commit alone imports a helper added in 2b70b5c4.

1. ID-like: done. is_id_like only for categorical/text or integer-valued numeric, n_rows > 1, unique == n_rows. Tests in test_session26.py (5 dataset_profile tests passed).
2. Batch extras: done. POST /deployments/{d}/batch `ignore_extra_columns` is now tri-state: absent = ignore (default), true = ignore, false = strict (old error). Job response (GET /batch-jobs/{id}, create) gains top-level `ignored_columns: string[]` (also stored in options.ignored_columns); extras stay in the output file. options.ignore_extra_columns now always true/false as sent (default true). SDK sends the param only when true, so default is lenient. test_batch_predictions 17 passed.
3. Drift: done. breach is `psi >= threshold` (drift_monitor.py + docstring); bucket_status in api/drift.py already used >= lower bounds (0.10/0.25/0.40), unchanged. resolve_ratio (0.8) was already in GET/PUT /deployments/{id}/drift-settings; test pins it. test_drift_alerts_retraining 39 passed.
4. Target: done. Experiments disagreeing -> most recently updated (updated_at, created_at) wins. New additive field `target_resolution` on GET /data-sources/{id}/recommendations and /profile: {column, source: "request"|"experiment"|"experiment_latest", experiment_id, experiment_name, candidates[]} (null when nothing resolved; request source has only column+source). `_resolve_target_column` kept (wrapper). Only Experiment is consulted (no pipeline target exists in the model). test_recommendations_api 12 passed, test_profile_signals_api 11 passed.
5. Imputation constant: done. ConstantTypedImputer: numeric selection parses fill_value (text or JSON number) to a number; unparseable -> StepValidationError code `step_fill_value_type` (existing code, en+es strings already present, params fill_value/step_id); text-only selections keep text. Validation (dataset-free) now accepts a numeric fill_value; dtype coercion can only happen at fit. Mixed numeric+text selection: number is applied to all columns. test_imputation_constant 4 passed, test_auto_impute 18 passed (earlier run), test_error_codes 7 passed.
6. Academy: done. submit_attempt and save_answers take BackgroundTasks; save_answers' stale close passes it. The 410 replies are now JSONResponse carrying the background task (an HTTPException would drop it); body shape unchanged {"detail":{code,message}}. test_academy_exams 40 passed (new params: submit, save, late_submit with a failing mailer).

Ruff check + format clean on all touched .py files (one import-order autofix applied).
Not verified: full web build; the first (red) run of each new test was not executed separately due to memory/time (tests are new, code was written alongside).

## Fix round 1
Merged feat/studio-v2 first. PYTHONPATH proof repeated (pycaret and pycaret_server both resolved under sv2-finda).
1. target_resolution visibility: resolve_target(db, user, ds_id) filters experiments by visible_project_ids (choice, candidates, experiment id/name). New tests/test_target_resolution_access.py (3 passed): no-grant member gets None, project-granted viewer never sees the hidden newer project, admin sees both. Typed `TargetResolution` pydantic model on RecommendationResponse (profile stays a plain dict).
2. ConstantTypedImputer per column: all-numeric -> parsed number or coded step_fill_value_type; text-only -> text form (number becomes text); mixed -> text columns text form, numeric columns parsed number, and a non-numeric fill keeps the old text behaviour (old specs with "unknown" still train). 7 tests passed (test_imputation_constant), test_auto_impute 18, test_error_codes 7. Not done: empty step_id in the coded error (reviewer's minor).
3. SDK batch_predict(ignore_extra_columns: bool | None = None): None omits, False sends "false", True "true"; test added (test_resources 20 passed). Docs en+es batch-predictions (default, ignored_columns, strict via =false) and changelog breaking notes incl. idempotency-key note. SDK BatchJob model does not expose ignored_columns yet (not done).
4. Wording "reaches or goes above / at or above" in drift docs, changelog and monitoring.json en+es. Also test_recommendations_api 12, test_profile_signals_api 11 passed. Ruff clean.
