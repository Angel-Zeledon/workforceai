# Design: key drivers and narrated summary (DRIVERS, 2026-12-07)

Branch feat/studio-v2-drivers (worktree sv2-drivers, from main 2b5700de). Market row 6 + 10 (Ola 6).

## What
1. **Why did it change**: pick a number (sum of a numeric column, or row count) and two sides of a table (two periods, or two groups); rank the segments (combinations of up to 3 columns) that carry the change. Deterministic pandas, no model, no LLM.
2. **Narrated summary**: a short text (3-6 sentences, each with `refs` to the table row it comes from). Template (en/es) always; optionally rewritten by the workspace LLM through `LLMRouter` (type `driver_summary`). Numbers come from the analysis: the LLM only sees pre-formatted facts and every number in its answer is checked against them (digits only, so 12,340 / 12.340 both pass); an unknown number discards the answer for the template (`llm_fallback`: no_llm | llm_failed | numbers_unverified).
3. **Saved summary ("digest")**: analysis + timetable (daily/weekly/monthly, tz) + language + use_llm + email delivery. Refresh re-reads the source (through `pred_schedules.runner.read_fresh_source`, so link/SQL sources refresh), re-runs, keeps the newest result on the row, mails recipients. Reuses the scheduled-prediction rules: only verified workspace members, one mail each, owner-identity runs, pause after repeated failures, failure mail once.

## Algorithm (`pycaret_server/drivers/analysis.py`)
Sides = `{start,end (exclusive), equals}`. Modes: last_period (week|month|quarter; last COMPLETE period vs the one before, based on the data's max date), trailing days, custom (dates and/or `equals`, so two-group comparison is the same code). Dimensions: user's list (<= 8) or auto (categorical 2..50 values, small-int columns <= 12 values), minus columns fixed by a side. For every combination of depth 1..max_depth (<= 3): one groupby of (baseline sum, current sum, row counts); keep groups with rows >= min_support x rows of both sides (pruning); top 300 per combination by |change|. Rank by |change|. Dedupe: if a child (more columns) carries 80-125% of its parent's change, the parent is dropped (the child says where exactly). Waterfall: greedy non-overlapping top 5 + "everything else" so start + deltas + other = end. Output also totals, pct, share_of_change (null when total change is 0), kind new/gone/moved, warnings (metric_missing_values, dimension_skipped_many_values, time_limit, baseline_is_zero, few_rows). Wording everywhere: where, not why.
Limits: `drivers_max_rows` 1,000,000 (413), `drivers_time_limit_seconds` 20 (returns partial + warning), <= 8 dims, depth <= 3, top <= 50, value text <= 60 chars.

## API (/api/v1)
- GET /data-sources/{id}/drivers/schema; POST /data-sources/{id}/drivers/analyze (members, demo ok; bucket `drivers`).
- POST /llm/data-sources/{id}/drivers/narrate (writers; `/llm/` prefix blocks demo; shares the `llm` bucket via `_require_llm_caller`).
- GET|POST /workspaces/{id}/driver-digests, GET|PATCH|DELETE /driver-digests/{id}, POST /driver-digests/{id}/run-now (writers write; demo blocked; run-now bucket 10 / 10 min).
Recipients list: existing GET /workspaces/{id}/prediction-recipients.
Errors: `drivers_*` codes, en+es in errors.json.

## Data model
Migration d6a4c8e1f3b5 (on c5f1a8d3e7b9): `driver_digests` (workspace, data_source CASCADE, name, enabled, config, timetable, timezone, language, use_llm, delivery, latest JSON, last_run_at/status/error_code/params, failure_notified_at, consecutive_failures, created_by SET NULL). Scheduler job `drv:<id>` hydrated in `register_jobs_from_db`; runs execute in the scheduler thread (bounded by row and time caps), no Job row.

## UI
New tab "Why it changed" on the data source page (DataProfile `?tab=why`): form (measure, compare mode segmented control, advanced: dimensions chips, depth, smallest part), result (3 KPI tiles, summary card with source chips, cascade bars, segments table, warnings, "not a cause" note), "Rewrite with my AI" and "Save as a recurring summary" (writers), list of saved summaries (run now, pause, delete, expand latest). HelpTips on every new term; en+es.

## Decided / flagged
- Chat with your data is NOT in main (branch feat/studio-v2-chatdata unmerged): no chat integration; `analysis.analyze(df, config)` is a pure function the chat can call later as one more tool.
- Only "sum" and "count" metrics (additive). Rates/means need a ratio decomposition: not done.
- Mail uses the shared English-only mailer chrome (footer/button), the summary lines are in the digest's language.
- Drift / prediction lines of the market text are not in the summary (scope was key drivers only).
- Plan limits (PlanLimits) not extended: digests are capped by the install setting only.
- Cron frequency refused for digests (daily/weekly/monthly only).
