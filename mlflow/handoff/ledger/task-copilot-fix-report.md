# COPILOT-FIX report

Branch feat/studio-v2-copilot, worktree C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-copilot
Commit: ef35c7a4 (on top of b535faae). Not pushed.

## STATUS: TESTS NOT VERIFIED
No test result exists for ef35c7a4. Runs cpfix2/cpfix-ci2 and cpfix3/cpfix-ci3 were killed on the VPS ("Terminated", no results). The retry cpfix4 was refused by vpspy.sh with: "VPS TEST RUNS PAUSED BY THE OWNER (2026-12-07): they slowed StockAI production. Do NOT run tests on the VPS". I stopped there, as instructed. cpfix1/cpfix-ci1 died with the local shell before running. Only local `py_compile` on all changed .py files was done (OK).

To verify when the pause ends: vpspy.sh on test_llm_copilot.py, test_llm_advisories.py, test_llm.py, test_llm_endpoints.py, test_public_api.py, test_error_codes.py, plus vpsci ALL (web changed).

## Fixes (each with a test)
- M1: `ConsultationContext.stored_prompt` (router.py) holds the prompt without `sample_rows` (`cp.stored_prompt`); the audit row never stores example rows. `copilot_proposal` prompts are returned as "" unless caller is author, workspace admin role (owner/admin/project_admin) or superuser; applied to list, GET and decision responses (api/llm.py `_prompt_hidden`). Same rule for rules-path rows. Tests: stored prompt equals sent prompt minus sample_rows; viewer and non-admin member see "" and no "C1000" cell / goal text in GET and list; admin and author see it; decision response hidden for non-author; rules row.
- S1: `include_sample` default False (API and UI checkbox). Checkbox label plus an InfoTooltip (outside the label) says rows go to {provider} (from workspace LLM settings; "the assistant" when none), cut to 30 chars, e-mails/long numbers masked, never saved. en+es strings. Tests: backend default has no sample_rows; vitest default unchecked, tooltip names Anthropic, checking sends true.
- S2: workspace-keyed limit `llm_ws` (`rate_limit_llm_workspace`, default 120 per existing window, env PYCARET_RATE_LIMIT_LLM_WORKSPACE, 0 disables). Non-csv_upload sources count 3 units. Tests: 3 members share cap of 3; database source takes 3 units. Decision: the second profile was NOT removed: it already runs only when a target is known and the task is supervised/unknown, and is needed then for leakage and task; for csv it is cached.
- S3: unknown and foreign dataset ids both give 404 data_source_not_found (same body). Test replaces the old 400 test.
- S4: `MAX_REASONING_CHARS = 1200`. Test.
- N1: `consultation_id` is null when the model call failed (no dangling audit id); UI skips decide() on null. Backend and vitest tests.
- N2: goal max 600 in schema and UI (`GOAL_MAX`); test 601 -> 422, 600 -> 200.
- N3: `_template_cards()` no longer takes `lang`. Test. (`build_prompt` still accepts `lang`, unused.)
- N4: decision docstring lists `copilot_proposal`.
- No new error codes (404 `data_source_not_found` and 429 reused; both already en+es). `workspace_id_mismatch` is no longer raised by copilot.

## Owner should know
- API change: copilot-propose now 404 (was 400) for a foreign dataset; `consultation_id` may be null; goal cap 600; include_sample default false. Existing API clients sending nothing get no sample rows.
- Old copilot consultation rows already stored in prod may contain sample rows in `prompt`; this fix only stops new ones and hides them from non-author/non-admin. A one-off scrub of existing `copilot_proposal` prompts is not done.
- Web files changed: CopilotBox.tsx, CopilotBox.helpers.ts, api/copilot.ts, PipelineStudioList.tsx, studio.json en/es, PipelineStudioList.copilot.test.tsx (mock gained llmApi.getSettings).
