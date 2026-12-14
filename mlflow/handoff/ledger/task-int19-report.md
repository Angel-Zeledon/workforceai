# INT19 report (branch feat/studio-v2-int19, worktree .worktrees/sv2-int19)

Base feat/studio-v2-int18 (3882a865). Merges, in order (no rebase, no force):
vision e6c0bde4 (merged at ebea6763 first, then merged again for e6c0bde4: api mem_limit/cpus in docker-compose.prod.yml, images_ingest_global=2, OPERATIONS.md),
autofe 9151b5a0, eupack 3e85d54a, uplift 4a164e9a (then merged again for f634c4db: site docs + nav.ts, clean), dataprep 4eb49481.
Plus 2 commits: alembic rechain, connect_errors fix. Head = fe1c51be (see `git log`).

## Conflicts (all resolved keeping both sides)
- vision: config.py PlanLimits (max_compute_agents + max_images/zip/embed, 3 plan dicts), upload_gate.py body_cap (agent artifact + image upload/predict).
- autofe: endpoints.ts (agencyApi + autofeApi), types.ts (agency + autofe types), en/es studio.json (compute+copilot + autofe), help/studio.json, app.py router imports, demo.py (_AGENCY + _AUTOFE), release notes.
- eupack: endpoints.ts/types.ts (agency+autofe + compliance), en/es errors.json, app.py (compute_agents, copilot, compliance), config.py PlanLimits (agency flag + max_record_retention_days), db/models.py (Client... + DeploymentCompliance), demo.py (_RECORDS).
- uplift: en/es errors.json, config.py (rate limits: compliance + uplift).
- dataprep: App.tsx (ImageSource + PrepareData lazy), DataSourcesSection.tsx lucide import (Blend + Images), en/es common.json, nav.json, data.json, errors.json, help/data.json, app.py routers (tracking + data_prep), config.py (agent_* + dataprep_*), worker.py (autofe + dataprep_run handlers, both registered).
JSON merges needed comma/brace fixes by hand; all locale JSON parse OK.

## Alembic (single head e8b2d4f6a1c3, 57 revisions, checked by script)
... c5f1a8d3e7b9 (public_forms) -> c5a9e2d7b1f3 (compute_agents) -> c5a1d7e3b902 (data_chat_turns) -> e4b7a2c9d1f6 (agency, INT18 head) -> e8b2d4f6a1c3 (deployment_compliance, eupack; down_revision rechained from c5f1a8d3e7b9).
Vision, autofe, uplift, dataprep add no migration. test_agency.py (asserts e4b7 parent + downgrade to c5f1a8d3e7b9) still valid. No test asserts a specific head.

## Extra fix
datasources/connect_errors.py line 240 had raw \x08 in a regex (intended \b): fixed (`\bssl\b|\btls\b`). Behaviour change: ssl/tls patterns now match; test_connect_errors.py may need to be in the run list (it is).

## Checks done locally
`python -I -m compileall -q services/api/pycaret_server` OK; all locale JSON parse; no conflict markers; no raw control chars in changed .py. docker-compose.prod.yml: PyYAML not installed locally, inspected: the added mem_limit/cpus lines are at the service-key indent (4 spaces) like `volumes:`/`healthcheck:` (diff is 4 lines, comment + 2 keys); not machine-validated.
Not checked locally: vitest mocks of "@/api/endpoints" that list api objects explicitly (agencyApi, autofeApi, compliance, uplift, dataprep, images): if a test fails with "x is undefined", add that api object to its mock.

## Tests to run later (NOT submitted)
pytest (services/api/tests): test_error_codes.py test_public_api.py test_demo.py test_upload_gate.py test_autofe_api.py test_autofe_onnx.py test_compliance.py test_external_deployments.py test_dataprep_api.py test_dataprep_engine.py test_dataprep_expr.py test_images_api.py test_images_embedder.py test_images_hardening.py test_images_hardening2.py test_images_hardening3.py test_images_ingest.py test_images_predict.py test_uplift.py test_connections_new_kinds_api.py test_connect_errors.py test_agency.py test_public_forms.py test_compute_agents.py test_migration_text_revisions.py test_account_limits.py test_academy_exams.py test_email_verification.py test_llm_endpoints.py test_data_refresh.py test_egress_wiring.py test_llm_copilot.py test_ask_data_api.py
vitest: ALL (vpsci) -- changed: AutoFeaturePanel*, compliance/CompliancePanel, dataprep/recipe.helpers, uplift/UpliftPanel, images/*, ImageSource, PrepareData, PredictTester.image, ImagePredictTester, endpoint.helpers, onnxImages, PipelineStudio*, UseCaseTemplates, studio.i18n.

Not pushed, not deployed. Ready for controller to submit.
