# WAVE9-WSOWNER report (GTM-5, workspace ownership transfer)

Branch feat/studio-v2-wsowner (from int20 1a8672bb). Commits: 81f15490 (API), 2f547f61 (web, docs, notes).
Design note: design-wsowner.md. Submitted wsowner-py1 and wsowner-ci1 (ALL), awaiting controller. NOTHING IS VERIFIED YET (no local runs).

## What was built
- Model/migration: table `workspace_ownership_transfers`, migration `a7c3e9b1d5f2` after `f1a3c5e7b9d2` (single head checked with a script; reversible).
- `api/ownership.py` (tag `workspace-ownership`, summaries on every route): propose (member or email, `leave_workspace`, `confirm_impact` required),
  impact preview, cancel, history, accept, decline, incoming list (banner), recover (superuser, owner inactive, reason >= 10 chars).
  7-day expiry evaluated on read; one pending offer per workspace; email-only match requires a verified email; accept re-applies the recipient's owned-workspace cap (limits move with `created_by`).
- Accept: `created_by` moves, recipient role `owner`, old owner `admin` (or removed and project roles dropped), old owner's workspace-bound API keys revoked, impact snapshot stored, audit events
  `workspace.ownership.{propose,cancel,accept,decline,recover}`, emails (English then Spanish in one message) to recipient / owner.
- Guardrails: members API refuses to remove/demote the owner; `DELETE /auth/me` refuses while the user owns a workspace with other members (`you_own_workspaces_names`) and closes the user's pending transfers; the sole-admin check now treats role `owner` as admin. Demo accounts blocked from propose/accept (demo.py table).
- Web: Settings > General > Owner (`WorkspaceOwnership`: transfer dialog with impact + confirmation, cancel, superuser recovery), `TransferBanner` in the layout, page `/workspace-transfers/:id` (email link), en+es strings, help tip `workspace.owner`, error codes en+es.
- Docs en+es: concepts/workspaces-and-projects (new "Transfer ownership"), guides/account (deletion rule). Release-notes entry added.
- Tests: `services/api/tests/test_ownership.py` (14 tests), updated `test_account.py`, `components/WorkspaceOwnership.test.tsx` (7 tests).

## Submitted
wsowner-py1: test_ownership, test_account, test_error_codes, test_public_api, test_careless_requests, test_demo, test_comments. wsowner-ci1: ALL.

## Decisions / open questions for the owner
1. Owner of record = `Workspace.created_by`; role `owner` on the member row is a label. Granting role `owner` via the members API does not make someone the owner.
2. Connections/secrets are workspace-scoped rows (`created_by` is audit only), so nothing "per user" exists to copy. They stay, are listed by name, and the new owner is told to re-enter/rotate. Nothing forces the reconnect (that would break pipelines).
3. No billing-contact field exists; billing emails go to admin-class members, so they reach the new owner. Provider payment methods are not moved.
4. Sole-member workspaces are still deleted with the account (existing behaviour); only owned workspaces with other members block.
5. Recovery skips the recipient's workspace cap (support action).
6. Emails are bilingual in one message (no per-user language is stored). No scheduler: expiry is lazy.
7. Existing test `test_delete_ok_when_another_admin_exists_and_keeps_workspace` was rewritten for the new rule; other existing tests that remove/demote a workspace creator through the members API could now get 409 (watch py1 results).
8. Code style: ruff was not available locally; ruff format was not run (some long lines in new files may need `ruff format`).
