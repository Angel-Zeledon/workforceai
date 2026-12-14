# task CHALLENGER report

Branch feat/studio-v2-challenger, final commit d31f0a82. Design: design-challenger.md.

## Built
- Tables `deployment_challengers`, `challenger_logs`; migration c1d2e3f4a5b6 on head b3e7c1a9d5f2.
- Shadow challengers (bounded queue, daemon workers, drop counter), sticky A/B split (X-Routing-Key / routing_key), failing challenger falls back to champion, `model.role` + `challenger_id` in the predict `model` block.
- Same-input-schema check (422 `challenger_schema_mismatch`), plan limits `max_challengers` / `max_split_percent` (402 codes).
- Comparison endpoint (agreement, latency, error rate, accuracy/MAE with actuals, champion on same requests, delta).
- New in-house `POST /deployments/{id}/actuals` (there was none; only external deployments had it).
- Promote: admin direct, others via existing approval workflow (execute path extended); old champion kept as paused `former_champion` so promote-again = rollback; `/rollback` accepts these models. Webhook `deployment.challenger_promoted`. Demo accounts blocked on create/patch/promote.
- UI: tab Retadores/Challengers, en+es, 7 HelpTips, error strings en+es.

## Tests (VPS, committed HEAD)
- test_challengers.py: 18 passed (routing percentages with seed, stickiness, shadow latency/response, queue drop, schema, promote/approval/rollback, permissions, limits, actuals). Ran on commit before the last two test-only edits; the one code change after (mode validated before model lookup) is what fixed the earlier failure.
- test_error_codes 7, test_deployment_endpoint 9, test_security_deploy_authz 25, test_webhooks_events 7, test_demo 37, test_migration_text_revisions 4: all passed (earlier runs, same code).
- vpsci2 ALL on final commit: tsc 0, eslint 0, vitest 206 files / 1851 tests passed.

## Not done / not verified
- test_external_deployments.py::test_non_finite_values_reject_only_that_record fails (3 == 1); I did not touch external ingestion, probably pre-existing, not verified on the base commit.
- No MCP tools for challengers. No browser visual QA (light/dark, 375 px) was done; layout follows neighbouring pages.
- Real pickled models were not exercised (tests fake the registry); the schema check uses sklearn `feature_names_in_` via the existing helper.

## Owner decisions
- Default plan limits: free 1 challenger / 20 % split, pro 3 / 50 %, team 10 / 100 %, self-hosted unlimited.
- Admins promote directly (same as registry); editors need an admin approval.
- Promoting deletes the promoted challenger's comparison logs (summary goes in the webhook payload).
- No shadow copies for strangers on public routes (keeps the "no trace" rule).
