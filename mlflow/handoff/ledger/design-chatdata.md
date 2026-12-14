# design-chatdata: "Ask your data" (2026-11-30)

Branch feat/studio-v2-chatdata. Worktree sv2-chatdata.

## What
A tab "Ask" on the data source page (DataProfile). The user asks in plain language or
fills a guided builder. Either way the result of a **query plan** (small JSON DSL) is
run by our own pandas code on the stored upload. The LLM never writes or runs code.

## DSL (version 1, strict, unknown keys rejected)
```
{ "select": [col],                       # raw rows mode only (no aggregations); <= 20
  "filters": [{"column","part"?,"op","value"?}],   # AND, <= 8
  "group_by": [{"column","part"?|"bins"?}],         # <= 3
  "aggregations": [{"fn","column"?,"as"?}],         # <= 6; fn count|sum|mean|median|min|max|nunique
  "sort": [{"by","direction"}],           # <= 2, "by" = an output column
  "limit": 1..200 (default 50),
  "chart": {"type": bar|line|scatter|histogram|box, "x"?, "y"?} }
```
ops: eq ne gt gte lt lte in not_in between contains starts_with is_null not_null.
`part` (datetime columns only): year quarter month day weekday hour. `bins`: 2..50 equal-width bins
of a numeric column. Column names are matched exactly against the real (cleaned) names; the type
of every value is checked against the column kind (numeric, categorical, boolean, datetime);
sum/mean/median need numeric. Chart axes must be output columns of the right kind.
Hostile input: non-object plan, bool as number, NaN/inf, giant lists/strings, nested values, unknown
keys, alias that shadows a column, regex (never used: `contains` is literal).

## Execution (pycaret_server/ask_data/executor.py)
Load stored upload (csv/parquet; connector kinds: 422 ask_source_unsupported) with a row cap
(`ask_max_rows`, demo lower), memory cap (`ask_max_memory_mb`), a deadline checked between every
pandas step (`ask_time_limit_seconds`), result capped at `limit` and 200 rows, groups capped.
Returns `{columns, rows, row_count_before, matched_rows, truncated_input, correlation?}` + a
Plotly figure built from the result (not stored; rebuilt on read).

## LLM (pycaret_server/ask_data/llm.py)
Through `LLMRouter.consult` (workspace key, BYO, local model, egress guard, audit row), type
`data_question` and `data_summary`. Call 1: system prompt + JSON {question, columns[name, kind,
range, up to 5 quoted sample values for low-cardinality text columns]}; output schema = LLMAdvice
whose `suggested_config_json` is the plan. Validation failure: one retry with the validator message,
then `ask_llm_unusable`. Call 2: only the computed table (<= 12 rows x 8 cols, cleaned) + plan, to write
one sentence (cleaned, links removed, <= 300 chars). Cell values never go in the system prompt;
UNTRUSTED_INPUT_RULE is appended. Summary failure never fails the answer (summary = null).

## API (all under /api/v1)
- GET  /data-sources/{id}/ask/schema      columns + kinds, operators, limits, `llm_available`
- POST /data-sources/{id}/ask/run         {plan} -> turn (no LLM; allowed for demo and viewers)
- POST /llm/data-sources/{id}/ask         {question} -> turn (editor+, demo blocked by the /llm/ prefix)
- GET  /data-sources/{id}/ask/turns       my conversation on this source
- DELETE /data-sources/{id}/ask/turns[/{turn_id}]
Workspace membership required everywhere; turns are per (data source, user). Rate limit: bucket `ask`
(user) `rate_limit_ask_user`/window (demo: lower); LLM route also shares the `llm` bucket.

## Data model
`data_chat_turns` (migration 20261130_1000_c5a1d7e3b902 on top of b3e7c1a9d5f2): id, created_at,
updated_at, workspace_id, data_source_id (cascade), user_id (cascade), source (llm|builder), question,
plan JSON, result JSON (<= 50 rows), summary, model, error_code, error_params. History bounded to
`ask_history_max` (40) per user and source, oldest pruned on insert.

## UI
`AskDataPanel` in the new tab "Ask": question box with 3 example chips (es/en), the answer card
(summary, small table, PlotlyFigure, "How this was computed" disclosure listing the plan in words
and as JSON), "Edit in builder", history list with delete one / clear all. Without an LLM the box is
replaced by the guided builder (measure, by, filters, sort, limit, chart type) using the same DSL.
HelpTips: askPlan, askBuilder.

## Open questions / decisions for the owner
1. Sample values do leave the server toward the workspace's own provider (the brief asks for it); the
   dataset consultant's "no values" rule is kept only for high-cardinality / free text columns.
2. Connector (SQL) sources are not queryable here (no stored copy); only uploads.
3. Viewers can use the builder (read compute) but not the LLM (existing LL-3 rule).
