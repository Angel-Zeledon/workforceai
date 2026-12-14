# task-chatdata report: "Ask your data"

Branch feat/studio-v2-chatdata (worktree sv2-chatdata). Design: design-chatdata.md.

## Built
- `pycaret_server/ask_data/`: `dsl.py` (strict plan DSL v1 + validator), `executor.py` (pandas runner with row, time, memory caps; Plotly figure builder), `llm.py` (plan call + summary call through `LLMRouter`, one retry with the validator message, summary cleaned: links stripped, one line, 300 chars).
- API `api/ask_data.py`: `GET /data-sources/{id}/ask/schema`, `POST .../ask/run` (builder, no model), `POST /llm/data-sources/{id}/ask` (question), `GET/DELETE .../ask/turns[/{id}]`. 14 new error codes en+es. OpenAPI tag `ask-data`.
- DB `data_chat_turns` + migration `c5a1d7e3b902` (on `b3e7c1a9d5f2`, single head). History per user and source, bounded (`ask_history_max`=40), deletable.
- Config: `rate_limit_ask_user` 60 / `rate_limit_ask_demo` 15 per 300 s, `ask_max_rows` 500k (demo 20k), `ask_max_memory_mb` 400, `ask_time_limit_seconds` 8.
- Web: tab "Ask" on the data source page (`AskDataPanel`, `askData.helpers.ts`), question box + 3 examples, answer card (sentence, table, chart, "How this was computed" with the plan in words + JSON, edit in builder, delete), clear conversation, guided builder when no model. es/en, 2 HelpTips.

## Tests (VPS, final commits)
- pytest: test_ask_data_engine 98 passed; test_ask_data_api 15 passed (final commit, label chatdata4); test_error_codes 7 passed; test_public_api 637 passed.
- vpsci ALL: tsc 0, eslint 0, vitest 210 files / 1907 tests passed.

## Decisions for the owner
1. Sample values (up to 5 quoted, 40 chars, only low-cardinality text columns) and min/max of numeric/date columns go to the workspace's own provider, as the brief asks; identifiers/free text never. The summary call gets at most 12 rows x 8 columns of the computed result. This relaxes the dataset consultant's "no cell values" rule for this feature only.
2. Only uploaded files (csv/excel/parquet) can be queried; SQL connector sources return `ask_source_unsupported` (no stored copy).
3. LLM goes through the workspace `LLMProviderSetting` router (BYO key, local/custom endpoints, egress guard, audit rows), not the `/llm/v1` alias gateway. Viewers can use the builder but not the model (existing LL-3 rule); demo accounts get the builder only, with lower caps.
4. Time cap is checked between pandas steps (a single huge pandas call is not interruptible); the memory and row caps bound that.

## Not done / not verified
- No browser visual QA of the panel (375 px, dark) was done; layout follows neighbouring components.
- Release notes / docs/revamp not touched.
