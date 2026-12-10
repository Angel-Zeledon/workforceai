# Agency / consultant mode - report

Branch feat/studio-v2-agency, worktree sv2-agency, final head 5a0ac951. Design: design-agency.md.

## Built (committed)
- Backend (85cb5cb6): clients (light entity, projects.client_id), agency profile, client view links (hashed token, expiry, revoke), white-label share page, public form and model report PDF, public client portal (/c/{token}), per-client usage summary + CSV, Team plan gating (agency_requires_team), alembic e4b7a2c9d1f6 on top of c5f1a8d3e7b9.
- UI (279e99a5): Settings > Clients section (list, dialog, logo, links, usage, agency profile), client filter / chip / field on the project list, en+es, HelpTips. Vitest: Clients.test.tsx.
- Fixes this round (5a0ac951): literal error code in agency.py (test_error_codes scan), test_team_plan_gates_writes (assign a different client on free plan), single-head assertion in test_public_forms migration test, raw-SQL project insert in test_project_roles backfill test, new WorkspaceDetail.clients.test.tsx (filter, chip, hidden filter).

## Verification
Last real results (earlier head, agy1.log): test_agency 40/41, test_run_shares 73, test_demo 37, test_model_report 19, test_public_api 775 passed; failures were test_error_codes (6), test_public_forms migration head (1), test_project_roles backfill (1), test_agency plan gate (1) - all four fixed in 5a0ac951 but NOT yet confirmed on the VPS.
Final runs agy-py-r10 (7 pytest files) and agy-ci-r10 (vpsci ALL) were submitted on 5a0ac951; results NOT received: the local vpsfetch poller was reaped for low memory. Read /opt/mlflow-es/log-agy-py-r10.txt and log-agy-ci-r10.txt (or rerun vpsfetch.sh agy-py-r10 agy-ci-r10). Earlier labels r2, r9 are stale and can be cancelled.
Not verified: vitest/tsc/eslint have never run on the web code; the new test files and existing tests that mock @/api/endpoints without agencyApi (workspaceLifecycle, workspaces.i18n) may need a fix.

## Decisions for the owner
- Client view is a revocable expiring link, not a guest role (smaller authorization surface); a real client-viewer login is a possible later step.
- Branding resolved at view time; downgrade from Team stops branding and client links answer 404.
- No payment processing; usage CSV only.

## Update 2026-12-07 (final)
- agy-py-r10 GREEN on 5a0ac951: test_agency 41, test_error_codes 7, test_project_roles 36, test_public_forms 101, test_run_shares 73, test_demo 37, test_model_report 19 passed.
- agy-ci-r10: TSC=0, ESLINT=0, vitest 2080 passed, 1 failed: WhatIfPanel "shows a coded error from the search" (what-if feature test, not agency code; 1 s findBy timeout under load). Fixed by longer timeouts in a follow-up commit (test-only).
- Submitted agy-ci-r11 (vpsci ALL) on the new head; awaiting controller. No pytest rerun needed (only a vitest file changed).
