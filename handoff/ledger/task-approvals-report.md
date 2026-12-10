# task APPROVALS report

Branch feat/studio-v2-approvals (worktree sv2-approvals, from main 2b5700de). Final commit 3d35d019 (+ no later changes). Design: design-approvals.md.

## Built
- Model approvals: workspace setting (Team plan, 402 otherwise), approvers = admins + up to 20 designated members, no self-approval unless sole approver, reject needs a reason, audit rows, email + webhooks (approval.requested/approved/rejected). Gates: new deployments (pending_approval/rejected statuses), challenger promote, scheduled retrain (becomes paused challenger + request), rollback admin-only while on. Off = every flow unchanged.
- Saved batch jobs (20 per deployment), holdout evaluation on a user file (50k rows, 10 MB, 10/min, file not stored), public status page (/status, JSON, Atom feed, 5-min probe, 90 days).
- Web UI en/es (approvals tab, inbox card, settings card, saved batch card, holdout panel, status page, HelpTips), vitest tests, docs en/es (4 pages + batch/webhook edits), migration a5e1c7d3b9f2 (single head).

## Tests (VPS)
- appr-py1 (commit before fixes): 775 passed + 2 failures in test_public_api / test_batch_definitions_and_holdout; model_approvals 9, public_status 2, error_codes 7, challengers 18, deploy authz 25, demo 37, retraining 40, webhooks 7, deployment_endpoint 9, batch 17, workspace_writes 9 all passed.
- Both failures fixed in 3d35d019 (missing openapi tags model-approvals and evaluations; class-order assertion in test). Submitted appr-py2 (those two files), awaiting controller.
- appr-ci1 (vpsci ALL) submitted earlier, was queued; NOT resubmitted. Web vitest/tsc/lint results are therefore NOT yet verified. The web code and new vitest files were never run.
- Possible stale runs: appr-py1 first fetch was killed locally; no duplicates resubmitted. appr-ci1 was submitted on a commit before 3d35d019 (web + docs same).

## Not done / not verified
- Web typecheck, lint, vitest (waiting on appr-ci1). Docs site i18n status shows other pages stale (pre-existing).
- No MCP tools for approvals. No release-notes/ADR entry.

## Owner decisions
- Approver = admins + designated members (no new membership role).
- Plan gate Team only (self-hosted always allowed).
- Rollback admin-only while approvals required.
- Scheduled retrain becomes paused challenger + request; the registry-stage workflow (/approvals) is untouched, not unified.
- Holdout does not detect overlap with training data (only duplicates inside the file).
- Status page minimal: 4 components.

## Update (later)
- appr-ci1 (earlier commit): tsc 0, eslint 0, vitest 2 failed / 2079 passed. Both were test timing issues (ApprovalsPanel "Asked by" read before the list loaded; StatusPage error alert needed longer than the retry). Fixed in 46835a71 (tests only).
- Submitted appr-ci2 (vpsci ALL) on 46835a71; appr-py2 (two pytest files, commit 3d35d019) still queued. Awaiting controller. Final commit: 46835a71.

## Update 2 (security review FIX)
- MUST 1: while approvals are required, a challenger can take a share of live traffic (add as split, or switch to split, incl. the paused challenger from a scheduled retrain) only if an approver already signed a request for that exact model; otherwise 409 `challenger_not_approved` (en/es). Promotion was already gated. Former-champion (rollback) challengers are exempt.
- MUST 2: holdout classification metrics vectorized (confusion matrix via bincount), distinct classes capped at 100 with 400 `evaluation_too_many_classes` (en/es).
- Tests added in test_model_approvals.py and test_batch_definitions_and_holdout.py. Submitted appr-py3 (approvals, holdout, challengers, error_codes, public_api files) on the final commit; appr-py2 and appr-ci2 still queued (not resubmitted; appr-py2/ci2 are superseded by py3 for python, ci2 still needed for web). Awaiting controller. Migration chains from c5f1a8d3e7b9 as the recsys one does; integrator to rechain.

## Update 3
appr-py3 failed only test_error_codes (en/es strings for challenger_not_approved and evaluation_too_many_classes had been inserted outside the "codes" object). Fixed and committed; submitted appr-py4 (test_error_codes.py). Other py3 files had no failures. Awaiting controller.
