# Verify2 API report (interim)
Worktree head at write time: fd59c302 (moved past 9ce5aff7). Tests run on the working tree as it was.

## Passed (0 failures so far)
- test_migration_text_revisions 4 (single head ok)
- test_academy_exams 37 (includes head e7c3b9a1d4f6 assertion)
- test_demo 36 (single head)
- test_email_verification 28
- test_project_roles 36
- test_public_contact 23
- test_recommendation_dismissals 10
- test_security_audit_secrets 29
- test_signup 16
- test_security_auth_sessions 25
- test_account 20
- test_google_auth 15

## Failures: none (class a/b/c: none)

## In progress
test_billing_onvo.py, then queued: academy_auth, academy_catalog, data_sources_uploads, data_source_usage, upload_normalize, pipeline_specs (step_dtypes/models/preview), step_spec_validation, trial_pipeline_spec_steps, runs, predict_schema, deployment_endpoint, drift_alerts_retraining, drift_alert_idempotent_open, error_codes, failure_codes.
Not run yet: engine tests, rest of services/api/tests. Files take 2-8 min each (machine under memory pressure).

## Update
Passed after interim: billing_onvo 25, academy_auth 42, academy_catalog 24, data_sources_uploads_api 6, data_source_usage_api 2, upload_normalize 10, pipeline_specs_step_dtypes 4, pipeline_specs_models 43.

## FAILURE (class a, minor/UX, not data-affecting)
test_pipeline_specs_preview.py::test_preview_imputation_fills_missing_values
before rows == [1.0,2.0,2.0,4.0], expected [1.0,2.0,None,4.0].
Root cause: POST /pipeline-specs/{id}/preview-step (services/api/pycaret_server/api/pipeline_specs.py ~l.894) builds "before" with compile_pipeline_spec(prefix, initial), which now (engine auto_impute change) prepends the AutoImputer input guard. With an empty prefix the guard median-fills "amount", so the "before" sample hides missing values. "after" is still correct (7/3), because the guard skips columns of a user imputation step. Fix: for "before" (and ideally the sample's raw view) compile with auto_impute=False when it works, or take before from the raw frame for empty prefix; or if intentional update the test.
Run stopped here per instructions. Not run: academy remaining none; data/pipeline_specs_* rest: step_spec_validation_api, trial_pipeline_spec_steps, runs, predict_schema, deployment_endpoint, drift_alerts_retraining, drift_alert_idempotent_open, error_codes, failure_codes, engine tests, rest.

## Continuation on head 40398006 (full per-file log: scratchpad summary2.txt)
All pass (api): step_spec_validation_api 11, trial_pipeline_spec_steps 3, runs 7, predict_schema 6, drift_alerts_retraining 40, drift_alert_idempotent_open 2, error_codes 7, failure_codes 12, batch_predictions 17, recommendations_api 12, run_ranking 9, admin_users_search_audit_email 9, analyses_codes 9, api 22, backup_restore 23, baseline_trial 22.
Engine all pass: auto_impute 18, bf4_scoring_and_tune 11, imputation_constant 7, recommender 36, step_validation 13, steps_autoprep 9, steps_encoding 7, target_encoding_setup 4.

### FAIL test_deployment_endpoint.py: 4 failed, 5 passed (class b, stale test fixture)
test_api_key_mode_predict_key_from_a_cookieless_client, test_public_mode_needs_no_credentials, test_public_alias_route_needs_no_credentials, test_cors_preflight_and_response_for_open_modes[public]: 400 prediction_failed_exc "pipeline artifact not found: file:///nonexistent.pkl".
Cause: new _ignored_columns() in api/deployments.py (called right after registry.predict, inside the same try) calls get_registry().input_columns(), which loads the artifact; the shared fixture fake_predict (tests/test_security_deploy_authz.py) only stubs DeploymentRegistry.predict. Real artifacts exist in prod so no user impact; fix the fixture (also stub input_columns). Minor hardening note: an exception in _ignored_columns would turn a successful prediction into a 400; consider wrapping it separately.
