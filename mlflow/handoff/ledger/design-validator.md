# design: independent model validation / segregation of duties (WAVE10 VALIDATOR)

Branch feat/studio-v2-validator (from int20 1a8672bb). Migration `a7d3e9c1b5f4` on head `f1a3c5e7b9d2`.

## Problem
Banks, fintechs and cooperatives must show that a credit or fraud model was challenged by someone who did not build it
(SR 11-7 "effective challenge"; EU AI Act human oversight). The existing model approvals ask "did an admin say yes"; they do
not say "was it independently validated, what was found, who closed it". We add a second, separate gate: validation.
We help produce the evidence an auditor asks for; we do not claim compliance with any regulator.

## Decisions
1. **Capability, not a new role.** The 7-role lattice is used everywhere (read-only sets, project caps, admin sets), a new
   role would touch all of them. "Validator" is a capability stored in `Workspace.config["validation"]["validator_ids"]`
   (same pattern as approvers). Only owners/admins grant it (audited: `validation_settings.changed`). A validator can be an
   external member with the existing `viewer` role: they read models and use the validation endpoints, which check the
   capability and not the role; viewer cannot export data or write anything else. Validators must be members, never
   service accounts. Superusers are NOT implicit validators (the capability is explicit, so the evidence names a person).
2. **Independence rule** (checked when the validator decides, and again when the model is promoted):
   validator is not a *builder* of the model (pipeline creator, origin run creator, creator of the run of its trial) and not the
   person who requested the validation; at promotion time the person who promotes is not the validator either.
3. **Subject = a fitted pipeline** (`pipeline_id`), plus the registered model version when there is one. One validation open per
   model; a rejected model needs a new request. A validation outlives deployments, so one approval covers every deployment of
   that model (and a later rollback to it).
4. **Setting** `Workspace.config["validation"] = {"required": bool, "project_ids": [..], "validator_ids": [..]}`. Off by default.
   `project_ids` empty = whole workspace; otherwise only models of those projects (pipeline project links or origin run's
   project). Owners/admins write it. No plan gating (license model).
5. **Everything immutable.** `model_validations` rows change only while open (state, decision, rationale) and are frozen after the
   decision (ORM guard). `validation_findings` content (severity, text, due date, owner) is never edited. Every state change is an
   append-only `validation_events` row with a SHA-256 chain (`prev_hash`, `hash`), so a deleted or altered row is detectable
   (`GET /validations/{id}` returns `chain_ok`). Nothing is deleted through the API. Each event also writes an `AuditLog` row.

## Data model
- `model_validations`: workspace, pipeline_id, registered_model_version_id, model_label, requested_by, request_note,
  state `open|approved|approved_conditions|rejected`, decided_by, decided_at, rationale, builder_ids (snapshot), conditions (snapshot
  of open findings when approved with conditions).
- `validation_findings`: validation, seq, severity high|medium|low, text(<=2000), due_date, owner_user_id, created_by,
  status `open|responded|closed` (cache of the event log), response, closed_by/at.
- `validation_events`: workspace, validation (nullable for overrides), finding, deployment, pipeline, kind
  (`requested|finding_added|finding_responded|finding_closed|finding_reopened|decided|override`), actor, payload JSON, prev_hash, hash.

## Flow
request (any writer) -> validators notified -> validator adds findings -> builder responds (`responded`) -> validator re-checks
(`closed` or back to `open`) -> decision `approve` (no open findings), `approve_with_conditions` (no open HIGH finding; open
medium/low are copied as conditions) or `reject` (rationale mandatory, 10..2000 chars).
High-severity open (or responded-but-not-closed) findings block both kinds of approval.

## The gate: every path that changes what a deployment serves
`validation.require_validated(...)` is called at: create deployment (pipeline and registry version), challenger promotion (direct,
model-approval apply and the legacy workflow execute), split mode of a challenger (live traffic), retrain promotion (becomes a
paused challenger + an automatic validation request), rollback of a deployment, and registry "production" flips
(promote, set current, rollback to version, workflow execute). Off = no change at all.
- Passes when the model has an approved(-with-conditions) validation whose validator is still not a builder and is not the actor.
- **Rollback / returning to a previous champion** passes when that model was ever validated (any past approved validation), with no
  new validation. Documented.
- **Emergency override**: only workspace role `owner` (or superuser); body field `emergency_override: {"reason": "..."}` (10..500
  chars) on the action. Writes an `override` event (+ audit row, + webhook `validation.override`, + email to owners/admins),
  and the deployment shows a red "Emergency override" banner until a later validation approves the served model. The flag appears in the
  deployment payload (`validation.override`), the compliance card/evidence and the audit log. No silent bypass: without a reason the
  call is refused.
- Errors: `validation_required` (409, with state/validation_id), `validator_cannot_promote` (403), `validation_override_owner_only`,
  `validation_override_reason_required`.

## API (tag `model-validation`)
`GET/PUT /workspaces/{ws}/validation-settings`; `GET/POST /workspaces/{ws}/validations`; `GET /validations/{id}`;
`POST /validations/{id}/findings`; `POST /validation-findings/{id}/respond`; `POST /validation-findings/{id}/recheck`
(`{outcome: close|reopen, note}`); `POST /validations/{id}/decision`; `GET /deployments/{id}/validation` (status panel:
required, status, latest validation, open findings, override); `GET /workspaces/{ws}/validation-overrides`.
MCP read tool `get_model_validation(endpoint_slug|deployment_id)`.

## UI
Approvals page: new "Validation" tab (inbox for validators: open validations, "my findings"), validation-settings card in Workspace
settings next to Model approvals (switch, project scope, validator picker). Deployment detail: "Validation" panel (status chip,
findings list with severity/due/owner, respond and recheck actions, decision dialog for validators, override banner). HelpTips for
validator, finding, effective challenge, emergency override. en + es.

## Notifications
Emails (existing mailer, best effort): validators when requested; requester + builders on decision and on new findings; validator when
the builder responds; owners/admins on override. Webhooks `validation.requested|decided|override`.

## Not built
Re-opening a decided validation (a new request is made instead); automatic expiry/periodic revalidation (future); validators for
agency clients; checking validator competence.
