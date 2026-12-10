# Task SCHEDPRED: scheduled predictions (feat/studio-v2-schedpred)

Worktree `.worktrees/sv2-schedpred`. Design: `design-schedpred.md`. Migration `c5a9e2d7b4f3` on `b3e7c1a9d5f2` (single head, reversible, tested on SQLite; Postgres types are plain JSON/String/Boolean/Integer/DateTime).

## Built
- Backend: `pred_schedules/` (timetable, output shaping, runner, delivery, recipients, limits, jobs/scheduler/purge), `api/prediction_schedules.py` (14 routes + public `GET /p/{token}.csv`), tables `prediction_schedules` / `prediction_runs`, worker handler `scheduled_prediction`, webhook events `prediction.completed` / `prediction.failed`, plan limits + install safety nets, 31 coded errors en+es.
- Web: deployment "Schedule" tab, 5-step wizard (data, when, list, delivery, review with real dry run of the first 20 rows), private-link card with copy buttons and the `=IMPORTDATA("...")` formula, run history with downloads, workspace list on the Schedules page; en+es copy, 5 HelpTips.
- MCP: `list_prediction_schedules`, `create_prediction_schedule` (confirm), `run_prediction_schedule` (confirm).
- Docs en+es: `guides/deployments/scheduled-predictions`, webhook events table, MCP tools table. nginx: no-log location for `/p/<token>.csv`; token redaction regex extended.

## Security checklist
Authorization (members read, editors write, link creation session-only), demo blocked (5 routes), SSRF via the existing drivers (HTTP driver is egress guarded; data source must be of the workspace, checked at save and at every run), mail only to verified workspace members (re-checked at send, caps 10 per schedule / 200 per workspace per day, one message per recipient), CSV formula injection (quote prefix on text cells and headers), link token (32 bytes, only SHA-256 stored, shown once, rotate/revoke, per-IP + per-token + miss rate limits, noindex, no-store, no-referrer, redacted from app logs and nginx, dies when the owner leaves or public links are off), owner re-validated at each run (leaving the workspace pauses the schedule), run caps per day and rows per run, failure mail once per streak, auto-pause after 10 failures.

## Tests (final commit e6f30cb7; web unchanged since 0b0a3c05)
- pytest `test_pred_schedules.py`: 35 passed (timetable, filter/sort/top N, CSV injection, roles, demo, session-only link, preview/run/download, change vs last run, coded failures + one failure mail, owner left, daily/schedule/plan limits, email recipients/caps/attachment, webhook, link create/rotate/revoke/rate limit/guards/log redaction, purge, stuck runs, SQL role, migration up/down).
- `test_error_codes.py` 7 passed; `test_run_shares.py` 73; `test_llm_endpoints.py` 124; `test_demo.py` 37; `test_account_limits.py` 23; `test_webhooks_events.py` 7; `test_billing.py` 26 (+12 skipped); `test_session33_phase9_schedules.py` 2; MCP `test_tools.py` 32.
- vpsci ALL: tsc 0, eslint 0, vitest 207 files / 1857 tests passed (11 new: helpers + Schedule tab).
- One race found and fixed by the tests: the final run status was committed before the failure mail / auto-pause bookkeeping; now committed together.

## Decisions / not done
- The webhook cannot carry the private link (only the hash is stored): it carries an authenticated `download_url` and a flag.
- Email is English only (all existing mails are).
- No workspace timezone exists: the timezone is per schedule (browser zone by default, then `workspace.config.timezone`, then UTC).
- The link needs the workspace "public links" switch and `PYCARET_PUBLIC_BASE_URL`.
- Result files of a deleted deployment cascade-delete their rows but not the files (a schedule delete does delete them).
- Uploaded-file sources always return the same rows; only connectors (database, web address) bring new ones.
- Not verified: real SMTP delivery, Postgres run of the migration, Google Sheets fetching a live link, the Caddy log config in front of nginx (hands-off).
- Commit trailer uses the harness attribution (Sonnet 5.5) instead of the one in brief-common.
