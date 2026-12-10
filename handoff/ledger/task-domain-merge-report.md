# task-domain-merge report (feat/studio-v2-domain, worktree sv2-domain)

## Status
Merge and local checks done. VPS verification (step 4) NOT completed: the runs never returned output.

## Merge
- `feat/studio-v2-int16` merged into `feat/studio-v2-domain` cleanly (merge commit `4d5a88c9`, first parent f85c80b4 + int16 head 2b5700de).
- Brought in: 500fd5da (predict status: coded refusals keep their status), 2b5700de (public-form report address).
- Report address: `services/api/pycaret_server/api/public_forms.py` and `pubform/page.py` use `sales@mlflow.es`, and `test_public_forms.py` asserts it. This matches the owner's scope change (email addresses stay on mlflow.es).

## Step 2 (renames)
- Carried over from the earlier commits 71b920e3 and f85c80b4. No further renames were needed in the int16 merge; its only changed lines are the address and the predict fix.

## Step 3 checks
- `git grep -i mlflow\.es`: only the legacy redirect list in `infra/docker/Caddyfile.mymlflow.example` (plus its pointer in `infra/docker/Caddyfile`), `docs/revamp`, and email addresses on mlflow.es. The email addresses are expected under the owner's scope change. Host-form matches were checked line by line and none remain.
- Local `compile()` on all 157 changed `.py` files: all compile. Two `SyntaxWarning`s (invalid `\u` escape) in `services/api/tests/test_audit_body_streaming.py`, pre-existing, not from this merge.

## Step 4 (VPS) — not completed
- Started at 20:43 (22:45 check): `domain-ci8r2` (vpsci ALL) and `domain-py7r2` (pytest on test_public_api, test_error_codes, test_email_verification, test_google_auth, test_public_forms, test_run_shares, test_tracking, test_tracking_compat, test_tracking_hardening, test_mcp_mount, test_academy_exams).
- Output files `LEDGER/vpsci-domain-ci8r2.txt` and `LEDGER/vpspy-domain-py7r2.txt` were still empty after about two hours. The local ssh poll loops have since exited, so the runs likely stalled or the server never reported done. I could not check the server directly (no SSH outside the scripts).
- No test totals on the final commit. Rerun is needed: `vpsci.sh <worktree> <label> ALL` and `vpspy.sh <worktree> <label> "<files>"`.

## Not verified
- All VPS checks listed above.
- Site and learn builds (not part of the brief's scripts; OG and Wordmark TSX edits not type-checked).

## Decisions for the owner
- Email addresses stay on mlflow.es (sales@, ops@, no-reply@), per the scope change.
- Report address for public forms is sales@mlflow.es, from the int16 follow-up.
