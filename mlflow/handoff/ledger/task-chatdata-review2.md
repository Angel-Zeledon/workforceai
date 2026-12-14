# Security review round 2: ASK YOUR DATA (feat/studio-v2-chatdata, head e4c97ffb)

Read-only, from `git diff main...HEAD`; nothing run (VPS: 31 passed per the controller; the fix report said ask_data_api had not been re-run on the final commit).

## Earlier MUST items, checked against the code
- M1 (DoS, no schema limit): FIXED. `ask_schema` calls `_rate_limit` (api/ask_data.py:358); every load runs inside `_slot()` (BoundedSemaphore, `ask_concurrency`=2, wait 3 s, then coded 429 `ask_busy` with Retry-After, :93-107); schema cache per data source and version token, 60 s (:258-282). The cache is read only after `_data_source` authorisation, key includes the demo flag (row cap differs), so there is no cross-user leak.
- M2 (prompts persisted and visible): FIXED. `redact=True` for both calls (ask_data/llm.py:165, :209); router stores `"(not stored)"` prompt, empty `response_json` and no config (llm/router.py diff), and logs the exception type only. In addition list/get of consultations now return only the caller's own rows unless superuser or workspace admin (api/llm.py `_sees_all_consultations`, 404 on others' rows).
- M3 (HTML in Plotly labels): FIXED. `_esc` escapes `& < >` for x/y values and axis titles (executor.py:393-429). The bar x labels pass through `_esc` before `str()`. Histogram/box/scatter use numeric data only.
- M4 (memory after the damage): ADDRESSED, though the fix report says it was not. `rows_allowed` (executor.py:~66-80) sizes the row cap from the header width and the budget before parsing, refuses wide files, `read_frame` uses `nrows`, `del blob`, no `.copy()`, filters are one boolean mask and one column-subset copy, `check_memory` multiplies by 3. Residual: load and `prepare` stay outside the 8 s deadline, but they are bounded by the 2-slot semaphore. Snapshot sources are read with `read_bytes()` with no size check before `rows_allowed` (api/ask_data.py:131-136); snapshots are system-produced, so only a SHOULD.
- Should-fix items done: tz/out-of-range dates normalised in `_date` (dsl.py:155-172), `inf` cleaned in `prepare`, generic exceptions in `execute` become `ExecutionError` -> coded 422 (executor.py:326), per-user overall history cap, workspace daily LLM cap (500/day, retry and summary each charged), keyless local providers via `setting_usable`.

## New checks (no blocking finding)
- Authz: every route goes through `_data_source` (membership; SQL kinds need the SQL role, same as profile). The model route additionally requires a writer role (viewer 403), the per-user llm limit, and is closed to demo accounts by `/llm/`. Turns are filtered by user_id and data source; delete and `before` anchors check the owner. Database/link sources use only the active snapshot of the same workspace (`snap.workspace_id != ds.workspace_id` check).
- Data to provider: schema (names, kinds, ranges, up to 5 samples of 40 chars for low-cardinality text columns) in call 1, 12x8 result cells in call 2. Same exposure as before, now not stored. No opt-out for admins (see S1).
- LLM stays advisory: the plan is DSL-validated, executor has no eval or regex, summary is cleaned (`plain_text` plus bare-domain removal) and rendered as text. No side effects reachable from the model.
- SSRF: unchanged, provider transports keep the egress guard. Keyless providers (`ollama`, `custom_openai_compatible`) send a dummy key; the guard still applies to `base_url`.
- Error codes: new ones (`ask_busy`, etc.) have en+es entries; `test_error_codes` passed.

## SHOULD (not blocking)
- S1. Add a workspace setting to turn off sending sample values and result rows to the provider, and say so in the help text.
- S2. Excel uploads still go through `read_csv` and return 410 `ask_data_unreadable` (UPLOAD_KINDS includes excel); either support it or return `ask_source_unsupported`.
- S3. Cap `read_bytes()` size for snapshots before `rows_allowed`.
- S4. Narrowing of `/llm/consultations` to own rows is a behaviour change for other consultation types (members no longer see colleagues' pipeline advice); confirm this is intended and add a note to the API docs.
- S5. Integration with feat/studio-v2-copilot: conflict on the `prompt=` line of llm/router.py and in api/llm.py list/get; resolve as `"(not stored)" if ctx.redact else _truncate(ctx.stored_prompt if ctx.stored_prompt is not None else ctx.user, 20_000)`.
- S6. The fix report says `test_ask_data_api.py` was not re-run on e4c97ffb after the two test fixes; the controller reports 31 passed, so confirm it covers that file.

VERDICT: SHIP
