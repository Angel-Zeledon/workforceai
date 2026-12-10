# INT18 report (branch feat/studio-v2-int18, worktree .worktrees/sv2-int18, head 3882a865)

Base feat/studio-v2-int17 (785d08ef) + merges (no rebase, no force): copilot (ef35c7a4), chatdata (e4c97ffb), agency (c9df83bc, added by controller message before any submit).

## Conflicts
- copilot: en/es studio.json (kept compute + copilot blocks), app.py router imports (compute_agents + copilot).
- chatdata: app.py (tracking_compat + ask_data routers), config.py (kept llm workspace rate limit + all ask_* settings), llm/router.py ConsultationContext (kept max_tokens/stored_prompt AND redact; audit row: redact wins, else stored_prompt or user).
- agency: en/es errors.json, help/workspace.json, nav.json, settings.json (all keys of both sides kept; JSON validated), app.py imports (agent_protocol + agency), test_public_forms.py head assertion (kept the generic single-head + descends-from-b9 version).

## Alembic chain (single head e4b7a2c9d1f6, 56 revisions, checked by script)
c5f1a8d3e7b9 (public_forms) -> c5a9e2d7b1f3 (compute_agents) -> c5a1d7e3b902 (data_chat_turns, down_revision rechained from c5f1a8d3e7b2) -> e4b7a2c9d1f6 (agency, rechained from c5f1a8d3e7b9). test_agency.py head assertion updated to expect c5a1d7e3b902 as parent. Copilot has no migration.

## Checks
compileall of pycaret_server OK; no control chars, no conflict markers in changed files; locale JSON parse OK.

## Submitted (one set only, after the agency merge; no superseded labels)
- i18-ci: vpsci ALL
- i18-py: test_llm_copilot, test_llm, test_llm_prompt_safety, test_ask_data_api, test_ask_data_engine, test_audit_body_streaming, test_upload_gate, test_tracking, test_tracking_compat, test_tracking_hardening, test_int17_onnx_wire, test_compute_agents (+_hardening, _round2, _e2e), test_onnx_sandbox_checks/_client/_service, test_error_codes, test_public_api, test_demo, test_agency, test_project_roles, test_public_forms, test_run_shares, test_model_report, test_migration_text_revisions.

Not pushed, not deployed. Awaiting controller (logs /opt/mlflow-es/log-i18-ci.txt, log-i18-py.txt).
