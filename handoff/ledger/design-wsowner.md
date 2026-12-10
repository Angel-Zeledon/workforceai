# Design: workspace ownership transfer (WAVE9-WSOWNER, finding GTM-5)

## Problem
The workspace "owner" is `Workspace.created_by`. Limits and storage accounting (`billing/account_limits.py`, `billing/plans.py:storage_pool`),
test-payment gating and the owned-workspace cap all read it. It can never change. When an employee leaves, an agency hands a
client workspace over, or a consultant finishes setting up, the company is stuck with a workspace owned by a person who is
gone; deleting that person's account either blocks (sole admin) or silently leaves the workspace owned by a deactivated user.

## How real SaaS does it (GitHub org, Slack, Notion, Google Workspace, Vercel)
- Owner proposes a transfer to a named person; the recipient must accept (email link plus an in-app prompt); it expires; the owner can cancel.
- On accept the recipient becomes owner, the previous owner stays as admin unless they choose to leave.
- Personal credentials never travel with the workspace: the previous owner's personal tokens are revoked, shared integrations are re-authorised by the new owner.
- An owner cannot leave or delete their account while owning workspaces; support (here: superuser) can assign a new owner when the owner is gone, with an audit reason.

## What we build
Data: one table `workspace_ownership_transfers` (migration `a7c3e9b1d5f2`, after head `f1a3c5e7b9d2`): workspace, from user, to user (nullable) + to email,
`leave_workspace`, status (`pending|accepted|declined|cancelled|expired`), `expires_at` (7 days), `resolved_at/by`, `impact` JSON snapshot.
Owner = `Workspace.created_by` (unchanged column, so all accounting follows with no other change). The member row of the owner gets role `owner`; the old owner becomes `admin`.

REST (tag `workspace-ownership`, all `/api/v1`):
- `GET  /workspaces/{id}/ownership` owner, whether the owner is gone, the pending transfer. Any member.
- `GET  /workspaces/{id}/ownership/impact` what a transfer changes: workspace-bound API keys of the owner that will be revoked, connections and secrets the owner created (listed, never copied or shown), recipient limits. Owner or superuser.
- `POST /workspaces/{id}/ownership/transfers` propose (`to_user_id` of a member, or `to_email`), `leave_workspace`, `confirm_impact` must be true. Owner or superuser. One pending per workspace. Emails the recipient (en+es).
- `GET  /workspaces/{id}/ownership/transfers` history (workspace admins).
- `DELETE /workspaces/{id}/ownership/transfers/{tid}` cancel.
- `POST /workspaces/{id}/ownership/recover` superuser only, only when the owner is deactivated/anonymised: `user_id` (an active member) + `reason` (>= 10 chars); audited.
- `GET  /workspace-transfers` incoming pending for me (in-app banner); `GET /workspace-transfers/{tid}`; `POST .../accept`; `POST .../decline`.

Accept (one transaction): re-check pending, not expired, recipient active and matched (same user id, or same verified email), recipient under the owned-workspace cap
(`check_workspace_create`, so the evaluation limits move with the owner); set `created_by`; recipient member role `owner` (added if missing); old owner -> `admin`, or removed
when `leave_workspace` (project roles dropped); revoke the old owner's API keys bound to this workspace (personal unbound keys are untouched); snapshot impact; audit; emails to both.
Billing: there is no billing-contact field; billing emails go to admin-class members, which now includes the new owner. Provider-side payment methods are not touched (documented).
Connections/secrets: they are workspace-scoped rows (`created_by` is audit only), encrypted, never readable through the API; they stay, the new owner gets a checklist of those the old owner created and should re-enter or rotate. Nothing is copied.

Guardrails: members API refuses to remove or demote the owner (409, transfer first); `DELETE /auth/me` refuses while the user owns a workspace that has other members
(409 `you_own_workspaces_names`, transfer or delete first); a sole-member workspace keeps its existing behaviour (deleted with the account, which the caller confirmed by typing their email).
Deleting an account cancels its pending outgoing transfers and declines incoming ones. Demo accounts cannot propose/accept.

UI: Settings > General gets an "Owner" section (owner, pending transfer with cancel, "Transfer ownership" dialog showing the impact and a confirmation checkbox; superuser recovery form when the owner is gone);
a pending incoming transfer shows as a banner on every page (accept / decline) and on a page `/workspace-transfers/:id` that the email links to. en+es, HelpTip on "owner".

## What we don't build
Billing-contact field, invoicing, moving a payment method between payers, automatic expiry job (expiry is evaluated on read), partial transfers, transferring single projects,
secret re-encryption or copy, per-user language for emails (each email carries English then Spanish).

## Open questions (safe defaults chosen)
- Sole-member workspaces are still deleted with the account (existing, documented) rather than refused.
- Role `owner` granted through the members API to someone else is not owner-of-record; only a transfer changes `created_by`.
