# CHATDATA-FIX report (2026-12-07)

Branch feat/studio-v2-chatdata, worktree sv2-chatdata, final head e4c97ffb (clean).

## Done
- 1e12ab1e: restored mangled escapes in ask_data/executor.py rows_allowed (SyntaxError).
- c288d04a: main merged; chatdata migration c5a1d7e3b902 chained after the fairness head.
- e4c97ffb: two test bugs in test_ask_data_api.py fixed (provider not scripted in test_consultation_history_is_private_to_each_caller; duplicate data source name "sales" in test_history_is_capped_per_user_overall_and_paged).
- Review items by code reading: M1 semaphore + schema rate limit + schema cache (api/ask_data.py ~81-101, 244-281; config ask_concurrency, ask_schema_cache_seconds); M2 prompts not stored (llm/router.py:259-261, ask_data/llm.py:165,209 redact=True); M3 label escaping (executor.py ~396); M4 only partly checked (check_memory still runs after load, executor.py:139, api/ask_data.py:157); should-fix: tz/inf/out-of-range dates (dsl.py:163-167, executor.py:126-134, 324-326), per-user history cap and daily workspace LLM cap (ask_history_user_max, ask_llm_daily_workspace), keyless providers (router.py:114).

## Verification
VPS runs on c288d04a (before the test fix): vpsci ALL TSC 0, ESLint 0, 222 files / 2059 passed, 2 skipped. pytest: ask_data_engine 109 passed; llm_advisories 6; security_minor_llm 1; public_api 716; error_codes 7; ask_data_api 29 passed, 2 failed (the two tests fixed in e4c97ffb).
NOT VERIFIED: test_ask_data_api.py on e4c97ffb. Runs cdfix2r2, cdfix3r2 were Terminated; cdfix5r2 refused because the owner paused VPS test runs (2026-12-07). Not retried.

## Not addressed or not confirmed
- M4 pre-load memory estimate (size is checked after loading) not implemented.
- Excel upload support in the ask route not confirmed.
- Unused column error_params (db/models.py:2139 is another model; chatdata column not re-checked) not confirmed.
