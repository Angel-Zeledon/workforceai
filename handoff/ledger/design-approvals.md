# design: model approvals, saved batch jobs, holdout evaluation, status page (task APPROVALS)

Branch feat/studio-v2-approvals (from main 2b5700de). Migration `a5e1c7d3b9f2` on head `c5f1a8d3e7b9`.

## What already exists (read first)
- `ApprovalWorkflow` (+ `/approvals/{id}/approve|reject|execute`): registry "promote to production" and challenger promotion for non-admins. Admin-signed, requester excluded. Kept untouched.
- Deployment `status != "active"` already blocks predict, batch, schedules, forms, what-if, MCP tools. So a deployment that is not yet approved just gets a new status: `pending_approval` / `rejected` (16 chars fits the column).
- The audit middleware logs every POST/PUT/PATCH/DELETE with the scrubbed body. Approval decisions also write one explicit semantic row (`approval.requested|approved|rejected`, `approval_settings.changed`) with the reason.
- Batch: file upload + job history exist (`/deployments/{id}/batch`). Schedules (data source -> email/link) exist. Missing: a *saved definition* to rerun with a new file.

## 1. Model approvals (the gate)
Per-workspace setting in `Workspace.config["model_approvals"] = {"required": bool, "approver_ids": [user ids]}`.
- Who can turn it on: workspace admin, only when the plan has `model_approvals` (new `PlanLimits.model_approvals`: free/pro false, team true, self-hosted always). Turning it off is always allowed. 402 `model_approvals_not_in_plan`.
- Approver role: workspace admins are always approvers; admins may designate up to 20 more members (writers, not read-only roles) as approvers. No new membership role (the 7-role lattice is used all over the code).
- A person never signs their own request, unless nobody else could (sole approver), same rule as promotions today.

When `required` is on, a change of what serves traffic is a request, state `pending` -> `approved` | `rejected`:
- `go_live`: creating a deployment (from pipeline or registry version) leaves it `pending_approval`; approve -> `active`, `live_since` restarts, `deployment.created` fires then; reject (reason mandatory) -> status `rejected`; the requester can re-submit (`POST /deployments/{id}/approval-requests`).
- `promote_challenger`: promoting a challenger (even by an admin) opens a request; approve runs the promotion (same code as today), then webhooks as today.
- Scheduled retrain: instead of repointing the deployment, the better model is added as a paused challenger and a `promote_challenger` request opens (decision settled `kept`, reason says so).
- Rollback stays possible (incident) but only for workspace admins while approvals are required, and is audited.
Without the setting nothing changes: every flow above behaves exactly as before.

Table `model_approvals`: workspace, deployment (CASCADE), kind, state, challenger_id, pipeline_id, model_label, requested_by, request_note, decided_by, decided_at, decision_reason, timestamps. One pending request per (deployment, kind, challenger).

Notifications: email to every eligible approver but the requester (on request), email to the requester (on decision), both best effort via the mailer; webhooks `approval.requested`, `approval.approved`, `approval.rejected`.

### API (all additive, /api/v1)
- `GET/PUT /workspaces/{ws}/approval-settings` (read: member; write: admin; demo blocked). Answer: `required`, `approver_ids`, `approvers` (id, name, email, kind admin|designated), `plan_allows`.
- `GET /workspaces/{ws}/model-approvals?state=` (members), `GET /deployments/{id}/model-approvals` (history per endpoint).
- `POST /model-approvals/{id}/approve` `{reason?}`, `POST /model-approvals/{id}/reject` `{reason}` (3-500 chars). Approvers only.
- `POST /deployments/{id}/approval-requests` `{note?}` re-submit a rejected deployment.
Errors (coded, en+es): `approval_not_required`, `model_approvals_not_in_plan`, `not_an_approver`, `cannot_decide_own_request`, `model_approval_not_found`, `model_approval_not_pending`, `approval_reason_required`, `approval_target_gone`, `approver_must_be_member`, `too_many_approvers`, `deployment_not_rejected`, `approval_already_requested`.

### UI
- Settings > Workspace: "Model approvals" card (switch, approver picker, plan note, HelpTips: approval, approver).
- Deployment page: banner when `pending_approval`/`rejected`, history list ("Approvals" tab body), approve/reject dialog with reason for approvers.
- Approvals inbox section in the Deployments list (pending count badge).
- Status badges + en/es everywhere.

## 2. Saved batch jobs
Table `batch_job_definitions` (workspace, deployment CASCADE, name, description, options {ignore_extra_columns}, created_by, last_run_at, run_count). Cap 20 per deployment.
`GET/POST /deployments/{ref}/batch-definitions`, `PATCH/DELETE /batch-definitions/{id}`, `POST /batch-definitions/{id}/run` (multipart file, same size caps, rate limit, idempotency as `/batch`), `GET /batch-definitions/{id}/runs`. A run is a normal `BatchPrediction` with `options.definition_id`, so downloads and history are the existing ones. Writers write, members read. UI: panel in the existing batch tab.

## 3. Evaluate on your own file (holdout)
`POST /deployments/{ref}/evaluations` (multipart: file, `target` optional - defaults to the model's target). The file is scored by the live model and compared with the real outcomes: classification accuracy / balanced accuracy / macro F1 and confusion counts; regression MAE / RMSE / R2 / MAPE guarded. Caps: 10 MB, 50 000 rows, rate-limited, synchronous. Warns about duplicate rows inside the file and about rows that exist in the model's own prediction logs? (see open questions). Stored in `holdout_evaluations` (metrics, details, filename, row counts) so the history shows trend vs the training score. `GET /deployments/{ref}/evaluations`, `GET /evaluations/{id}`, `DELETE`. The input file itself is not stored.

## 4. Public status page
`status_samples(component, day, checks, failures)`: a 5-minute probe (api, database, predictions via registry self-check, training queue) upserts today's row; 90 days kept. `GET /api/v1/public/status` (no auth, cached 30 s, no internals), `GET /api/v1/public/status/feed.xml` (Atom, one entry per day with failures). SPA route `/status`. Incident policy text on the page (what we publish and when).

## Limits and safety
Approver list <= 20; reasons <= 500 chars; evaluation rows 50 000; saved jobs 20 per deployment; public status exposes component names and daily percentages only.

## Open questions
- Approvals for registry stage changes use the older admin-signed workflow; unifying both is future work.
- Overlap with training data in holdout evaluation is not detected (training frames are not kept per model); only duplicates inside the file are flagged.
