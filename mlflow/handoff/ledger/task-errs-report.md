# task-errs report: API error codes, grid fallback, web localisation

Branch `feat/studio-v2-errs`. Envelope: `{detail, code, params}` (detail unchanged for compatibility). Catalogue: `apps/web/src/i18n/locales/{en,es}/errors.json` (`codes.<code>`). Guard: `services/api/tests/test_error_codes.py`.

Total codes: 406.

## Known limits

- ~45 sites forward `str(exc)` from drivers/engine/LLM: they carry a generic code (`bad_request`, `invalid_request`, `upstream_error`, `payload_too_large`, `gone`, `internal_error`, `not_found`) and the web shows the generic sentence with the server text as details.
- Run failures stored on a run/trial (`error` text from the engine at execution time) are not coded yet.
- `demo_*` codes live in `pycaret_server/demo.py`, which is gitignored (`demo*.py`) and therefore NOT in git on this branch base; its errors keep the old `{code, message}` detail and are not in the scan.

## Codes by file

### api/admin.py

`cannot_deactivate_yourself`, `cannot_demote_the_last_active_superuser`, `this_endpoint_requires_a_platform_superuser`, `user_not_found`

### api/analyses.py

`analysis_failed_name_exc`, `analysis_not_found`, `bad_request`, `data_source_not_found`, `either_inline_csv_or_data_source_id`, `internal_error`, `invalid_request`, `name_kind_required`, `unknown_analysis_kind_kind_available_list_kinds`

### api/api_keys.py

`api_key_not_found`, `can_only_revoke_your_own_api_keys`, `scope_admin_can_only_be_granted_by`

### api/audit.py

`workspace_not_found`

### api/auth.py

`an_account_with_this_email_already_exists`, `confirmation_email_does_not_match`, `could_not_allocate_a_workspace`, `current_password_is_incorrect`, `email_is_not_configured`, `invalid_credentials`, `invalid_refresh_token`, `new_password_must_differ_from_the_current`, `public_sign_up_is_disabled`, `terms_must_be_accepted`, `this_reset_link_is_invalid_or_expired`, `this_verification_link_is_invalid_or_expired`, `too_many_requests_try_again_later`, `user_inactive`, `you_are_the_last_active_superuser_promote`, `you_are_the_only_admin_of_names`

### api/backup.py

`backup_archive_expands_past_the_max_bytes`, `backup_archive_has_more_than_max_members`, `bad_size_for_name`, `database_has_existing_data_pass_confirm_true`, `database_json_is_missing`, `database_json_is_not_valid_json`, `database_json_is_size_bytes_more_than`, `database_json_is_unreadable`, `database_json_must_map_table_names_to`, `duplicate_member_name`, `empty_upload`, `member_name_escapes_the_artifact_dir`, `member_name_is_larger_than_declared`, `member_name_is_truncated`, `member_name_is_unreadable`, `name_is_a_link_or_special_file`, `restore_failed_and_the_artifact_rollback_was`, `restore_failed_while_loading_the_backup_the`, `restoring_needs_needed_bytes_of_free_disk`, `table_name_must_be_a_list_of`, `the_archive_could_not_be_read_nothing`, `unexpected_directory_name`, `unexpected_member_name`, `unknown_column_s_unknown_in_table_name`, `unknown_table_name_in_database_json`, `unsafe_member_name_name`, `upload_is_not_a_gzip_compressed_tar`

### api/batch_predictions.py

`batch_job_is_status_no_result_file`, `batch_job_not_found`, `deployment_not_found`, `deployment_status_is_status_cannot_serve`, `result_file_is_missing`, `unsupported_file_type_upload_a_csv_xlsx`, `upload_exceeds_value_mb_cap`, `uploaded_file_is_empty`

### api/billing.py

`billing_is_not_enabled_on_this_server`, `body_exceeds_limit_bytes`, `invalid_signature`, `this_workspace_already_has_a_subscription_change`, `this_workspace_has_no_billing_account_yet`, `workspace_owner_or_admin_required`

### api/comments.py

`comment_cannot_be_empty`, `comment_not_found`, `only_the_author_can_edit_a_comment`, `only_the_author_or_a_workspace_admin`

### api/connections.py

`a_table_or_a_query_is_required`, `connection_not_found`, `file_uploads_are_not_connections_upload_the`, `name_is_required`, `only_a_workspace_admin_or_the_secret`, `secret_not_found`, `secret_not_found_in_this_workspace`, `send_either_a_table_or_a_query`, `unknown_kind_kind_available_connector_kinds`, `value_is_required`, `your_workspace_role_cannot_run_queries_against`

### api/cv_settings.py

`where_column_groups_is_the_group_column`, `where_does_not_apply_to_time_series`, `where_fold_groups_column_groups_does_not`, `where_fold_groups_groups_is_the_target`, `where_fold_groups_is_set_but_fold`, `where_fold_groups_must_be_a_column`, `where_fold_must_be_an_integer_from`, `where_fold_strategy_must_be_one_of`, `where_fold_strategy_strategy_needs_fold_groups`, `where_fold_strategy_stratifiedgroupkfold_is_only`, `where_group_aware_cross_validation_only_applies`, `where_must_be_an_object`, `where_only_applies_to_classification_and_regress`, `where_ts_groups`, `where_unknown_keys_unknown`

### api/data_sources.py

`could_not_parse_csv_exc`, `could_not_parse_excel_file_exc`, `could_not_parse_excel_file_it_is`, `could_not_parse_parquet_file_exc`, `could_not_read_the_uploaded_csv_check`, `data_source_name_already_exists`, `data_source_returned_no_rows_nothing_to`, `kind_must_be_one_of_allowed_use`, `no_driver_registered_for_data_source_kind`, `payload_too_large`, `uploaded_file_no_longer_exists_in_storage`, `upstream_error`

### api/deployments.py

`auth_mode_must_be_one_of_workspace`, `cannot_delete_pipeline_while_deployments_still_r`, `deployment_has_no_pipeline_id_orphaned_row`, `endpoint_slug_must_match_a_z0_9`, `endpoint_slug_slug_already_in_use`, `model_model_name_has_no_production_version`, `model_model_name_is_in_production_but`, `model_model_name_not_found_in_workspace`, `model_not_found`, `only_a_workspace_admin_can_make_a`, `payload_must_include_a_non_empty_rows`, `pipeline_id_is_required`, `pipeline_not_found`, `prediction_failed`, `prediction_failed_exc`, `registered_model_not_found`, `run_has_no_promotable_artifact_no_trial`, `run_status_is_status_only_succeeded_runs`, `target_pipeline_is_not_in_the_same`, `target_pipeline_not_in_this_workspace`, `this_api_key_is_bound_to_another`, `underlying_pipeline_row_missing`, `underlying_pipeline_row_missing_deployment_is_or`, `version_not_found`

### api/describe.py

`not_found`

### api/drift.py

`drift_report_not_found`, `owning_deployment_missing`, `window_end_must_be_window_start`

### api/drift_alerts.py

`alert_is_already_resolved`, `drift_alert_not_found`, `read_only_role_cannot_acknowledge_alerts`, `status_must_be_one_of_alert_statuses`

### api/experiments.py

`experiment_name_already_exists_in_project`, `experiment_not_found`, `invalid_task_task_must_be_one_of`

### api/external_deployments.py

`at_most_max_records_records_per_request`, `body_must_be_records_non_empty`, `body_must_be_valid_json`, `external_deployment_not_found`, `ingestion_rate_limit_exceeded`, `invalid_or_revoked_monitor_key`, `platform_must_be_one_of_platforms`, `trial_not_found_in_this_workspace`

### api/git_repos.py

`project_id_doesn_t_belong_to_this`, `project_not_found`, `provider_must_be_github_gitlab_gitea_bitbucket`, `provider_url_are_required`, `repo_is_disabled_enable_it_first`, `repo_isn_t_bound_to_a_project`, `repo_not_found`

### api/governance.py

`action_failed_name_exc`, `approval_is_status_can_t_approve`, `approval_is_status_can_t_reject`, `approval_is_status_must_be_approved_first`, `approval_not_found`, `no_handler_for_target_kind_target_kind`, `only_a_workspace_admin_can_approve_a`, `required_approvals_must_be_an_integer`, `required_approvals_must_be_at_least_1`, `target_kind_action_required`, `target_version_not_found`, `this_promotion_needs_an_approval_from_a`, `user_has_already_approved`, `you_cannot_approve_your_own_promotion_request`

### api/llm.py

`a_decision_was_already_recorded_for_this`, `changing_the_base_url_requires_entering_the`, `consultation_not_found`, `could_not_read_csv_exc`, `debug_is_for_failed_runs_only_run`, `gone`, `no_llm_provider_configured_enabled_for_this`, `only_a_successful_pipeline_suggestion_can_be`, `only_csv_upload_data_sources_are_supported`, `provider_must_be_one_of_providers`, `run_is_in_state_status_wait_for`, `the_pipeline_assistant_does_not_support_time`, `this_pipeline_has_no_data_source_to`, `workspace_id_mismatch`, `your_workspace_role_cannot_edit_pipelines`, `your_workspace_role_cannot_run_llm_consultations`

### api/members.py

`cannot_demote_the_last_admin_of_this`, `cannot_remove_the_last_admin_of_this`, `invalid_role_role_valid_valid_roles`, `member_not_found`, `no_user_with_email_email_ask_them`, `target_user_is_deactivated`, `user_disappeared`, `user_is_already_a_member_of_this`

### api/model_library.py

`model_library_row_not_found`, `unknown_task_task_valid_valid_tasks`

### api/model_selection.py

`date_column_must_be_a_column_name`, `fold_must_be_an_integer_from_min`, `fold_strategy_must_be_one_of_fold`, `forecast_horizon_fh_must_be_an_integer`, `model_model_id_has_no_parameter_name`, `model_model_id_is_listed_more_than`, `model_model_id_mode_must_be_one`, `model_model_id_params_must_be_an`, `model_selection_forecast_must_be_an_object`, `model_selection_forecast_only_applies_to_time`, `model_selection_forecast_unknown_keys_unknown`, `model_selection_models_i_id_must_be`, `model_selection_models_i_must_be_an`, `model_selection_models_must_be_a_list`, `param_expected_boolean`, `param_expected_integer`, `param_expected_number`, `param_value_not_allowed`, `tuning_folds_range`, `tuning_grid_not_discrete`, `tuning_grid_too_large`, `tuning_method_invalid`, `tuning_must_be_object`, `tuning_n_iter_range`, `tuning_n_trials_range`, `tuning_no_search_space`, `tuning_no_search_space_after_manual`, `tuning_optuna_missing`, `tuning_task_unsupported`, `tuning_timeout_range`, `tuning_unknown_keys`, `unknown_model_model_id_for_task_task`

### api/monitoring.py

`comparator_must_be_one_of_valid_comparators`, `destination_kind_must_be_one_of_valid`, `invalid_ts_ts`, `key_is_required`, `metric_value_required`, `rule_not_found`

### api/notebooks.py

`content_must_be_a_json_object`, `content_must_be_an_ipynb_nbformat_cells`, `content_not_json_serialisable_exc`, `could_not_fetch_notebook_bytes_exc`, `could_not_write_notebook_exc`, `failed_to_start_session_error`, `name_required`, `notebook_bytes_are_not_valid_json_exc`, `notebook_not_found`, `session_not_found`

### api/pipeline_specs.py

`a_forecast_horizon_of_setup_with_setup2`, `a_pipeline_named_name_already_exists`, `a_time_series_pipeline_needs_a_target`, `dataset_has_no_known_schema`, `dataset_not_found`, `date_column_is_the_series_being_forecast`, `step_step_id_message`, `target_column_target_column_does_not_exist`

### api/pipeline_templates.py

`pipeline_template_not_found`, `target_column_is_required_for_task_when`

### api/plots.py

`column_name_required`, `could_not_compute_the_kind_plot_exc`, `could_not_determine_run_task_type`, `dataset_not_found_or_unreadable`, `eda_kind_kind_not_yet_wired`, `feature_a_target_b_both_required`, `no_saved_pipeline_for_this_run_call`, `plot_task_kind_is_registered_but_its`, `run_snapshot_is_missing_the_target_column`, `the_series_is_too_short_for_this`, `trial_has_no_stored_pipeline_artifact_yet`, `unknown_eda_plot_kind_kind`, `unknown_plot_kind_kind_for_task_task`, `unknown_time_series_plot_kind_kind`

### api/project_access.py

`min_role_role_on_this_project_required`, `pipeline_spec_not_found`, `run_not_found`, `trial_not_found`, `your_workspace_role_is_read_only`

### api/project_members.py

`a_workspace_role_is_read_only_and`, `not_a_member_of_this_workspace`, `user_already_has_a_role_on_this`, `user_has_no_role_on_this_project`, `workspace_admins_are_owners_of_every_project`

### api/projects.py

`project_name_already_exists`, `your_workspace_role_cannot_create_projects`

### api/public_contact.py

`that_was_too_fast_please_check_the`

### api/recommendations.py

`this_pipeline_has_no_dataset_so_it`

### api/registry.py

`invalid_status`, `only_a_workspace_admin_can_move_a`, `registered_model_has_a_version_in_production`, `registered_model_name_already_exists_in_workspac`, `version_is_already_in_production_nothing_to`

### api/retraining.py

`pipeline_spec_id_is_not_a_live`, `unknown_primary_metric_spec_source_known`

### api/runs.py

`cohort_column_cannot_be_the_target`, `could_not_coerce_rows_to_dataframe_exc`, `could_not_load_the_holdout_dataset`, `could_not_load_the_holdout_dataset_to`, `could_not_reload_pipeline_exc`, `cross_validate_failed_exc`, `data_source_id_has_no_on_disk`, `data_source_referenced_by_this_run_no`, `experiment_row_missing_for_run`, `format_kit_requires_target_one_of_kit`, `method_must_be_bagging_or_boosting`, `notes_must_be_a_string_or_null`, `per_fold_cv_not_supported_for_task`, `pipeline_has_active_deployments_delete_those_fir`, `pipeline_predict_failed_exc`, `project_row_missing_for_experiment`, `registered_model_version_has_active_deployments`, `rows_must_be_a_non_empty_list`, `run_snapshot_is_missing_the_target_column_2`, `run_status_is_status`, `run_status_is_status_only_succeeded_runs_2`, `the_baseline_trial_is_a_reference_model`, `the_dataset_of_this_run_could_not`, `trial_has_no_stored_pipeline_artifact`, `trial_has_no_stored_pipeline_cannot_use`, `trial_has_no_stored_pipeline_older_runs`, `trial_pipeline_file_no_longer_exists_on`, `trial_pipeline_object_no_longer_exists_in`, `trial_status_is_status_only_succeeded_trials`, `unknown_column_column`, `unknown_export_format_export_format_must_be`

### api/sample_data.py

`another_request_is_creating_the_same_sample`, `could_not_read_the_header_of_sample`, `data_source_display_name_already_exists_in`, `data_source_name_already_exists_in_this`, `name_must_be_non_empty`, `sample_dataset_name_default_task_has_no`, `sample_dataset_sample_name_is_in_the`, `sample_dataset_sample_name_not_found_in`

### api/schedules.py

`a_relative_spec_margin_is_a_fraction`, `data_source_target_id_not_in_workspace`, `deployment_already_has_a_kind_schedule_dup`, `deployment_target_id_not_in_workspace_workspace`, `drift_check_target_id_must_equal_workspace`, `experiment_target_id_not_found`, `experiment_target_id_not_in_workspace_workspace`, `external_deployments_cannot_be_retrained_and_pro`, `field_must_be_a_number`, `field_must_be_greater_than_0`, `no_handler_registered_for_kind_kind`, `schedule_cron_must_be_a_non_empty`, `schedule_interval_seconds_must_be_30`, `schedule_interval_seconds_must_be_an_integer`, `schedule_must_be_an_object`, `schedule_must_contain_interval_seconds_or_cron`, `schedule_not_found`, `spec_feature_thresholds_must_be_an_object`, `spec_key_must_be_a_string`, `spec_key_must_be_an_integer_1`, `spec_margin_must_be_a_number_0`, `spec_margin_type_must_be_absolute_or`, `spec_min_samples_min_samples_cannot_exceed`, `spec_resolve_ratio_must_be_in_0`, `unknown_kind_kind_must_be_one_of`

### api/setup.py

`instance_already_bootstrapped`, `use_api_v1_auth_me_with_an`

### api/templates.py

`template_not_found`

### api/trials.py

`name_must_be_a_string_or_null`, `no_explainability_data_for_this_trial`, `trial_is_promoted_to_a_pipeline_un`

### api/use_case_templates.py

`another_request_is_creating_this_template_s`, `sample_dataset_sample_dataset_for_this_template`, `your_workspace_role_cannot_create_projects_or`

### api/webhooks.py

`event_types_must_be_non_empty`, `unknown_event_types_invalid_valid_valid_event`, `webhook_not_found`

### api/workspaces.py

`workspace_admin_required`, `workspace_name_already_exists`

### auth/deps.py

`access_token_expired`, `access_token_revoked`, `admin_privilege_required`, `api_key_expired`, `api_key_revoked`, `api_key_user_inactive`, `email_unverified`, `invalid_access_token`, `invalid_api_key`, `missing_credentials`, `workspace_bound_api_keys_are_not_supported`, `wrong_token_type`

### auth/scopes.py

`this_api_key_lacks_the_required_scope`, `this_endpoint_needs_an_interactive_session_api`

### billing/plans.py

`plan_limit`

### idempotency.py

`a_request_with_this_header_is_still`, `header_must_be_1_max_key_len`, `header_store_unavailable_retry_later`, `header_was_already_used_with_a_different`

### ratelimit.py

`api_key_rate_limit_exceeded_retry_after`

### runs/dispatch.py

`data_source_belongs_to_a_different_workspace`, `data_source_kind_kind_not_yet_supported`, `data_source_missing_path_in_config`, `every_candidate_model_is_disabled_in_the`, `experiment_s_project_row_missing`, `invalid_plan_plan_must_be_one_of`, `must_supply_sklearn_dataset_data_inline_or`, `plan_create_requires_model_id`, `the_data_source_s_file_could_not`
