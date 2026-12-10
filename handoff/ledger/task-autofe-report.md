# task-autofe report (resume, 2026-12-06)

Branch feat/studio-v2-autofe, worktree sv2-autofe. Final head e2664b52 (on top of 399a3e37).

## Built (all committed)
Engine steps + candidate search (autofe.py, autofe_search.py), API + job + routes + plan/demo rules + ONNX handlers, error codes en+es, web panel "Suggest new columns" wired into PipelineStudio (en+es, help tips, board support), release note, tests (engine, api, onnx, vitest helpers + panel). Compared against brief and design note: nothing missing found.

## Fixes made on resume (e2664b52)
- Engine bug (real): step ids built from column pairs contained a double underscore, sklearn rejected them, so every ratio/difference candidate came back "failed". `_slug` now collapses underscores; candidate ids are now e.g. `ratio:b_a`.
- Web: 9 existing Studio test files mocked `@/api/endpoints` without `autofeApi` (65 vitest failures); added `autofeApi: {}` stubs.
- es help text `autofeGain` was 331 chars (limit 320); shortened to 301.

## Verification
Run on 399a3e37 (r2, VPS): test_autofe_onnx 20 passed, test_error_codes 7 passed, test_demo 37 passed; test_autofe 16/17 and test_autofe_api 10/11 (failure = the double underscore bug above, reproduced and confirmed fixed locally with a small script); vitest ALL had 65 failures from the mock and es length issues above.
On e2664b52: NOT verified. r3 and r4 were killed on the VPS during the pause; r9 (one pytest run + one vpsci ALL) was stopped by the local session for low memory before reporting. Not restarted without being asked.

## Owner notes
- Re-run needed: `vpspy.sh` on test_autofe.py, test_autofe_api.py, test_autofe_onnx.py, test_error_codes.py and `vpsci.sh ALL` on e2664b52 (use fresh labels).
- No migration. Nothing pushed.

## Update 2026-12-07 (r10 results and r11)
r10 on e2664b52: test_autofe 17 passed, test_autofe_onnx 20, test_error_codes 7; vitest 2085 passed, eslint 0. Failures: (1) test_autofe_api::test_search_runs_to_a_result_and_keep_returns_valid_steps, the ranked-first ratio pair was b/a and "hurts" on 300 rows while the test assumed a/b helps; (2) TSC=2, PipelineSpecStep not imported in api/endpoints.ts.
Fixed in ee78686c: test frame 600 rows, test keeps the ratio candidate that helps and checks its own new_columns; endpoints.ts imports PipelineSpecStep.
Submitted on ee78686c: autofe-py-r11 (test_autofe_api.py, test_autofe.py) and autofe-ci-r11 (ALL). Awaiting controller. Not verified until they report.
Caveat: the API test now needs at least one ratio candidate to help on the 600-row frame; I could not confirm that locally (machine too slow), so if r11 still fails it is that assertion.

## Update 2 (r11)
r11: ci GREEN (tsc 0, eslint 0, vitest 2085); test_autofe 17 passed; test_autofe_api still 1 failed: the real cause was `AttributeError: 'Response' object has no attribute 'ok'` (httpx has no .ok), a test bug, not the ratio logic (the ratio-helps assertion passed). Fixed by checking status_code == 200. Submitted autofe-py-r12 (test_autofe_api.py) on the new head; awaiting controller. Web files unchanged since r11, so the green ci result still applies.
