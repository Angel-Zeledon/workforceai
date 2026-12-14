# Security review: "Ask your data" (feat/studio-v2-chatdata)

Read-only static review of `git diff main...HEAD` in sv2-chatdata. Nothing was run. Paths are relative to `services/api/pycaret_server/` unless stated. Line numbers are those of the branch head.

Verdict: CHANGES (4 must-fix, 9 should-fix). The DSL, the executor and the authorization are sound. The gaps are in availability on a shared VPS, prompt retention, and Plotly label rendering.

## What holds up (verified by reading)

- **DSL validation (`ask_data/dsl.py`)**
  - Every object goes through `_obj`, which rejects unknown keys (:103). Lists are bounded: select 20, filters 8, group_by 3, aggregations 6, sort 2, IN 50, text 100, limit 1..200, bins 2..50.
  - Columns are looked up only in the real column dict (:123), so there are no column-name tricks. Sort and chart refer to output names only.
  - Operators are checked per column kind (:66). Numbers must be finite and within 1e18 (:134). Dates must parse as ISO (:154). Aliases are restricted by regex (:73) and cannot collide with a real column.
  - There is no regex anywhere: `contains` uses `regex=False` (executor.py:206) and `starts_with` uses `.str.startswith` on lowercased text. So no ReDoS.
- **Executor (`ask_data/executor.py`)**: no `eval`, `query`, `df.eval`, `numexpr` or string-built code. Operators and functions come from fixed branches and `pandas.agg("<fn>")` with `fn` from a whitelist. There is no pivot.
- **Authorization (`api/ask_data.py`)**
  - Every route calls `_data_source`, which applies `_require_access` on the data source's own workspace (:55-60). The turn id is checked against both user and data source (:416).
  - History is filtered by `user_id` (:383, :399). Delete and clear are scoped to the owner.
  - The LLM route requires a writer role (viewers are blocked by `_require_llm_caller`) and is closed to demo accounts by the `/llm/` prefix (demo.py:199).
- **Provider and key**
  - The key is always the workspace's own `LLMProviderSetting` (router.py:123, :183). There is no fallback to a platform key.
  - Provider clients use the egress-guarded transport (llm/providers/openai_provider.py:44 and anthropic_provider.py:43), so a `base_url` pointing at an internal address is blocked.
- **Model output**
  - The plan is JSON validated by the DSL.
  - `clean_summary` (ask_data/llm.py:112) strips links and markdown characters, and the UI renders the summary as a React text node (AskDataPanel.tsx:566-569). The summary cannot become HTML or a markdown link.
  - A dataset-level injection can only choose a plan over the same data source's columns, which the caller can already read. It cannot reach other sources or other workspaces.
- **Prompt quoting**: the prompt is JSON (`json.dumps`). Column names and sample values pass through `clean_text`, and `UNTRUSTED_INPUT_RULE` is appended. Samples exist only for categorical columns with 30 or fewer distinct values, 5 per column, 40 chars each.
- **Migration**: it only creates a table, with CASCADE foreign keys and an index per FK. The downgrade is symmetric. I did not verify that `down_revision b3e7c1a9d5f2` is the current head.

## MUST-FIX

### M1. `/ask/schema` has no rate limit, and nothing caps concurrency (api/ask_data.py:226-262, :78-107)

- `ask_schema` calls `_prepare` and `column_facts` and never calls `_rate_limit`. Any member, viewer included, can call it without limit.
- Every request, including `ask_run`, re-reads the whole upload (up to 64 MB) and parses up to 500k rows. Then `prepare` makes a `.copy()` (executor.py:90). `column_facts` runs `nunique` and `value_counts` on up to 200 columns.
- There is no cache, no semaphore and no per-workspace or global limit. FastAPI runs these sync routes in a threadpool of about 40 threads.
- Exploit:
  1. Sign up and upload a 60 MB CSV.
  2. Loop `GET /data-sources/{id}/ask/schema` from 20 connections.
  3. Each thread holds hundreds of MB to over 1 GB, and the CPU is saturated. The shared VPS OOMs or stalls for everyone.
  4. A small farm of free accounts scales the attack, because the 60 requests per 5 minutes per-user limit does not apply to this route and is per user, not global.
- Fix:
  - Rate-limit the schema route.
  - Add a process-wide `threading.BoundedSemaphore(2)` (or similar) around `_prepare` and `execute`, returning 429 or 503 when it is busy.
  - Cache the prepared schema per data source id and file mtime for a short time.

### M2. Prompts and answers persist in `llm_consultations`, visible to every workspace member and never deleted (ask_data/llm.py:144-152 and :186-194; llm/router.py:238-240; api/llm.py:967-990)

- `router.consult` stores `prompt=ctx.user` (up to 20k chars). It contains the question, the column sample values, and up to 12 rows by 8 columns of the result. It also stores `response_json`.
- `list_consultations` returns those rows to any workspace member. The only filter is by project (`project_id` is NULL here, so nothing is hidden). The schema returns `prompt` in full (`LLMConsultationRead`).
- Exploit:
  1. A viewer (or a low-privilege member) calls `GET /workspaces/{ws}/llm/consultations?limit=500`.
  2. They read every colleague's questions and the result rows of other users' data sources.
  3. This defeats the per-user conversation isolation and the owner's "delete" button, since deleting turns never touches these rows.
- There is no retention or purge for them.
- Fix: do not persist the prompt for `data_question` and `data_summary` (store a hash or an empty prompt), or exclude those types from the list route. Delete the matching consultation rows when a turn is deleted, and add a purge job.

### M3. HTML in Plotly labels (executor.py:362, :370, :373-374; no sanitization in the web `plotlyLayout`/`PlotlyFigure`)

- `go.Bar(x=[str(v) ...])` sends raw cell text as tick labels. `xaxis_title` and `yaxis_title` are raw column names. `clean_text` leaves `<`, `>` and quotes alone.
- Plotly renders a subset of HTML in labels, including `<a href>`, and it is clickable.
- Exploit: a CSV has a category cell `<a href="https://evil.example/login">Session expired, sign in</a>`, or a header with the same text. A collaborator who opens "Ask your data" and asks for a bar chart sees a clickable phishing link inside the chart. The summary text is protected, but the chart is not.
- Fix: before building the figure, replace `<` with `&lt;` and `>` with `&gt;` (or strip them) in every label, title, x value, and in the stored `names`. Test it with a cell `<a href=...>`.

### M4. Memory cap is checked after the damage, and the real peak is a multiple of it (ask_data.py:91-98; executor.py:90, :113-116, :300, :308, :322)

- `check_memory` measures only the final `p.df`, after `read_csv` and `prepare`. At that point the original frame, the `.copy()` and any datetime conversions have already been allocated.
- During execution each filter does `df[mask]` (a copy), then `df[select]` (a copy), then `sort_values` (a copy). The real peak per request is roughly 3-4 times the 400 MB limit, about 1.2-1.6 GB, with no global bound (see M1).
- Worst single call within the caps: with 500k rows, 3 group keys, `nunique` over up to 200k groups, or a two-key `sort_values` on string columns, a single pandas call can take multiple seconds on a loaded VPS and cannot be interrupted. `deadline()` is only checked between calls (executor.py:292).
- `read_frame`, `prepare` and `column_facts` run outside the 8 s time limit altogether.
- Fix:
  - Estimate size before building the frame (file bytes times a factor, or `nrows` times the number of columns), and lower `ask_max_rows` for wide files.
  - Drop the original before copying.
  - Count transient copies in the budget (check `memory_usage` x 3 against the setting).
  - Run `execute` in a worker with `RLIMIT_AS` or a subprocess if hard limits are needed. The soft deadline is acceptable only together with M1's semaphore.

## SHOULD-FIX

1. **500s from valid plans (no catch around `executor.execute`; api/ask_data.py:154-172).**
   - A tz-aware datetime filter value such as `2020-01-01T00:00:00+00:00` passes `_date` (dsl.py:154) and then fails in executor.py:202 (tz-naive vs tz-aware comparison, `TypeError`).
   - `0001-01-01` passes `date.fromisoformat` and raises `OutOfBoundsDatetime`.
   - `pd.cut` on a column with `inf`, or an all-NaN column, raises `ValueError` (executor.py:235).
   - Each gives an unhandled 500 (and a stack trace in the log) instead of a 422. Catch `Exception` in `_run`, normalise tz and bounds in `_date`, and clean `inf` in `prepare`.
2. **Storage growth.** `_plain` keeps 500 chars per string (executor.py:167). A turn can be 200 rows x 20 columns x 500 chars, about 2 MB of JSON, times 40 turns per (user, source) (config `ask_history_max`), with no per-user, per-workspace or global cap on sources. `list_turns` returns all of it and rebuilds Plotly figures for each turn (ask_data.py:381-387, :175-193). Cut cell text to about 100 chars and rows stored to 50 (the UI shows `TABLE_ROWS`), add an overall per-user quota, and paginate.
3. **LLM cost and rate limits.**
   - One question can make 3 provider calls (plan, one retry, summary) but costs one `ask` hit and one `llm` hit.
   - There is no per-workspace limit, so a member (or a leaked token) can burn the owner's provider budget: 30 questions per 5 minutes, about 90 calls, per user.
   - Add a per-workspace daily cap, and count the retry.
4. **Local model not supported.** `llm_available` (ask_data.py:218-220) and `build_provider` (router.py:156) both require `api_key_encrypted`, so a keyless local gateway shows "unavailable" even though the design says it is supported.
5. **Excel uploads fail.** `UPLOAD_KINDS` includes `excel_upload` and `parquet_upload` (uploads.py:72) but `_prepare` reads everything with `read_csv` unless the URI ends in `.parquet` (ask_data.py:91). Excel returns 410. Parquet uploads are converted to CSV at upload (data_sources.py:531-542), so the parquet branch is probably dead; I found no parquet-bomb path, but remove it or bound it if it is kept.
6. **Plain-domain phishing in the summary.** `plain_text` only strips URLs with a scheme or `www.` (prompt_safety.py:53-57). An injected text like "verify at evil dot-com/login" survives as text. Low impact (text only, no link), but the summary prompt could ask for numbers only, and the UI could label it "AI-written".
7. **Retention of sample values and results at the provider.** Column samples and 12 result rows go to the workspace's provider on every question. Say so in the workspace LLM settings and in `help/data.json`, and let admins turn off samples.
8. **Logging.** The ask code does not log questions or values (good). `router.consult` calls `_log.exception` (router.py:202) with the provider error, which may echo parts of the prompt. Confirm the production log level and retention.
9. **Unused column `error_params`** (db/models.py, migration:47). Drop it, or fill it, so it does not collect data unreviewed. `ask_history_max` is also enforced per (source, user) only, which allows `ask_history_max` times the number of sources rows.

## Checked and found fine

- Group-by cardinality: a 200,000-group cap (executor.py:25, :245) applies after `ngroups`, which is cheap relative to the group count. Bins at most 50. Date parts come from a fixed table. Huge IN lists are capped at 50. Sort and limit cannot exceed 2 keys and 200 rows.
- Column names that look like injection: `clean_text` and JSON quoting. They can influence the plan only within the dataset's own columns.
- `ask_run` and the turn routes require only membership, which is intended ("reading is not spending"). Demo accounts get the builder only, with 20k rows and 15 requests per window.
- SSRF through a local model `base_url`: covered by the existing egress guard on the provider transports. I did not re-audit the guard.

## Not verified

- The Alembic head of `b3e7c1a9d5f2`.
- Production Plotly version behaviour for `<a>` in tick labels (based on Plotly's documented HTML subset).
- Whether the reverse proxy limits request concurrency.
