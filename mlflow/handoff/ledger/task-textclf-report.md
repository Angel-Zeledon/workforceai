# TEXTCLF report (final)

Branch feat/studio-v2-textclf, worktree .worktrees/sv2-textclf. Final head: 115deaab (includes merge of feat/studio-v2-vision at ebea6763, VISION-FIX3).

## Built
Text classification on CPU: text column -> multilingual-e5-small int8 ONNX embeddings in a bounded child process (JSON frames, strict reply validation, scrubbed env, rlimits, watchdog) -> derived numeric table -> normal tabular training -> deployable predict endpoint that accepts raw text. Routes, errors (en+es), UI card, results tab, tester, forms textarea, guide and HTTP reference en+es, image pin and ADR. See design-textclf.md.

## This session
- Merged feat/studio-v2-vision (only test_upload_gate.py changed, no conflicts).
- Fixed the 3 pytest failures from textpy1: clean_text now drops control characters (NUL etc.) instead of turning them into spaces; embed_child docstring no longer contains the word "pickle" (source-scan test); dead-child test now asserts the service transparently replaces a killed child.
- Fixed the 2 vitest failures from textci1: card limits assertion awaits the async capabilities text; matrix summary assertion matches the real worst mistake (billing read as shipping).

## Verification on 115deaab
- vpsci ALL (label textci2r2): tsc 0, eslint 0, vitest 237 files passed, 2148 passed, 2 skipped (2150).
- pytest: NOT VERIFIED on the final commit. Run textpy3r2 was killed in the lane after ~2 h waiting; the VPS runs were then paused by the owner (vpspy exits with code 3, 2026-12-07). Last real pytest result is textpy1 on the earlier head: 23 passed, 3 failed in test_texts_service.py (the three fixed above, fixes untested). test_texts_api.py, test_csv_text.py, test_migration_text_revisions.py, test_error_codes.py, test_upload_gate.py, test_images_predict.py were not re-run on the final head.

## To do when the VPS reopens
bash vpspy.sh <worktree> textpy6r2 "services/api/tests/test_texts_service.py services/api/tests/test_texts_api.py services/api/tests/test_csv_text.py services/api/tests/test_migration_text_revisions.py services/api/tests/test_error_codes.py services/api/tests/test_upload_gate.py services/api/tests/test_images_predict.py"

## Not done (by design, see brief)
Vector resume cache, batch/schedule/challengers on text deployments, fine-tuning, MCP quick_train for text, per-row explanation, language detection.

## Owner notes
Model licence MIT (multilingual-e5-small), pinned revision and hash; no torch added. Child network containment is best effort, not a privilege boundary.

## Update 2026-12-07 (TEXTCLF-FIX) - head c3b81ee1
STATUS: submitted c10-textclf-py and c10-textclf-ci, awaiting controller.
c9 had 5 failures in test_texts_api.py; clean_text was NOT the cause. Fixes:
- Stranger POST text-features answered 403: source_for now answers 404 to non-members on writes too (viewers still 403). Tightens the check.
- two-classes test: 6 rows in 2 classes is text_too_few_rows by design (MIN_ROWS 10); test corrected.
- NUL in a predict body is refused 422 by RequestHygieneMiddleware (kept); the test now uses BEL for the control-char case (clean_text still strips NUL, covered by test_texts_service).
- public deployment needs a workspace admin; test deploys public as admin.
- IndexError: models without predict_proba give empty "top"; test tolerates empty top (inferred from the filtered log, not a traceback; verify in c10).
Control-char scan of all .py: only datasources/connect_errors.py (raw \x08 inside r"" regexes, meant as \b), already on origin/main, left untouched.

## Update 2026-12-07 (review MUST: tenant starvation) - head see git log
STATUS: submitted c11-textclf-py (test_texts_api, test_texts_service, test_error_codes), awaiting controller. c10-textclf-py/ci still queued on the previous head (c3b81ee1), not resubmitted; c11 supersedes c10-py.
- Weighted budget (deployments.py _charge_text_units): 1 unit = 500 chars (cut at the cap, min 1 per text). Per deployment (all callers, default 3000/min) and per IP for anonymous callers (600/min). Whole request refused with 429 text_predict_budget_exceeded + Retry-After, nothing counted when refused. Settings PYCARET_RATE_LIMIT_TEXT_UNITS_{IP,DEPLOYMENT,WINDOW_SECONDS}.
- Fairness (texts/service.py admission(workspace_id)): at most texts_predict_workspace_slots=2 of the 7 slots per workspace, 429 text_predict_workspace_busy + Retry-After 2; text_predict_busy now also carries Retry-After; no leak of the count when the pool is full. Also applied to public forms.
- en/es errors.json and docs rows added. Tests: 3 in test_texts_api, 3 in test_texts_service. Locally verified: test_error_codes 7 passed, new service admission/units tests pass; API tests and child tests cannot run on this Windows PC (child spawn fails), so they run only on the VPS.

## Update (c11 result)
c11: test_texts_service 29 passed, test_error_codes 7 passed, test_texts_api 23 passed, 1 failed (test_predict_validation_and_limits: NUL case got 422 from RequestHygieneMiddleware). My earlier replace of \x00 by \x07 in that test had silently not applied; now applied. Submitted c12-textclf-py (test_texts_api.py), awaiting controller.
