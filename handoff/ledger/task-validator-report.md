# task-validator report (WAVE10 VALIDATOR)

Branch feat/studio-v2-validator, commit 95b249bc (from int20 1a8672bb). Design: design-validator.md.
Submitted validator-py1 and validator-ci1 ALL; awaiting controller. Nothing was run locally (VPS only), so results are UNVERIFIED.

## Built
- Setting `Workspace.config["validation"] = {required, project_ids, validator_ids}`; off by default; optional per-project scope.
- Capability, not a role: validator_ids on the workspace config (owners/admins grant, audited). An external `viewer` can be a validator.
- Tables (migration a7d3e9c1b5f4 on f1a3c5e7b9d2): model_validations, validation_findings, validation_events (SHA-256 chained, append-only). ORM guards block edits/deletes of events, decided validations and finding content.
- Flow: request -> findings (high/medium/low, text, due date, owner) -> builder responds -> validator closes/reopens -> decision approve / approve_with_conditions / reject with rationale. High open findings block both approvals; plain approve needs zero open findings.
- Independence: validator is not builder (pipeline creator, origin run creator, trial run creator), not the requester; at promotion the promoter is not the validator.
- Gate `validation.require_validated` on: create deployment (pipeline + registry version), rollback, challenger promote (direct, model-approval apply, legacy workflow execute), split mode (add + patch), retrain promotion (parks as paused challenger + auto validation request), registry production flip (promote, set_current, rollback-to-version, workflow execute). Rollback/former champion to any ever-validated model needs no new validation.
- Emergency override: owner role (or superuser), `emergency_override: {reason}` 10..500 chars in the action body; override event + audit row + webhook validation.override + email to admins; red banner on deployment (`validation_override` in the deployment payload) until a validation approves; shown in the compliance card JSON and PDF.
- REST (tag model-validation): validation-settings, validations (list/request/get), findings, respond, recheck, decision, deployments/{id}/validation, validation-overrides. MCP read tool `get_model_validation`.
- UI: Validation panel in the deployment Approvals tab, override banner, workspace inbox in Models > Approvals, settings card (General). en+es, 4 HelpTips. Docs en+es "Model validation" section (nav), webhook table rows, MCP tables.
- Emails to validators/requester/builders/admins via the existing mailer (best effort).

## Tests written (not yet run)
services/api/tests/test_model_validation.py (13 tests), vitest ValidationPanel.test.tsx and ValidationSettingsCard.test.tsx, MCP test_get_model_validation_*.
py1 files: test_model_validation, test_error_codes, test_public_api, test_model_approvals, test_challengers, test_compliance, test_drift_alerts_retraining, test_webhooks_events, mcp test_tools.

## Not done / risks
- No test for retrain parking or registry-production gating (code paths written, untested). Release-notes entry not added (docs/revamp is off-limits per CLAUDE.md).
- Existing tests that assert exact deployment keys, card keys or the MCP tool list may need updates (MCP tools test lists get_model_validation in READ_ONLY; other wave branches adding tools will conflict there at integration).
- Chain head detection assumes one writer at a time per workspace (a concurrent fork would flag chain_ok false).
- Findings cannot be added after a decision; a new validation is the route (documented).

## Decisions for the owner
- Validator = capability flag in workspace config, not a new role or membership column (least invasive, no migration on memberships).
- Superusers are not implicit validators. Override is owner-only (not admin).
- Rollback to ever-validated models skips validation (documented in docs).
