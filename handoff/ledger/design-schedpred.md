# Design: scheduled predictions (SCHEDPRED)

Goal: "every Monday, the customers at risk in your email or in a spreadsheet".

## What
A *scheduled prediction* belongs to a deployment: data source (re-read on every run) + timetable (daily / weekly / monthly at an hour in a time zone, cron for advanced) + output shaping (filters, sort, top N, columns, id columns) + delivery (email to members, private CSV link, signed webhook).

## Data model (migration c5a9e2d7b4f3, on b3e7c1a9d5f2)
- `prediction_schedules`: workspace, deployment, data_source (SET NULL), name, enabled, timetable JSON, timezone, output JSON, delivery JSON, link_token_hash (unique, SHA-256 only), link_created/rotated_at, last_run_at/status, failure_notified_at, consecutive_failures, created_by (identity runs act as).
- `prediction_runs`: schedule, job, status, trigger (schedule|manual), timings, rows_in/matched/out, output_uri/bytes/expires_at, error + error_code/params, details (summary, delivery, warnings).
Own APScheduler jobs (`pred:<id>`, tz-aware CronTrigger) hydrated at startup next to the ScheduledJob ones; a tick only creates a PredictionRun + Job (`scheduled_prediction`), executed by the worker or the in-process executor (as file batch jobs).

## API (/api/v1)
deployments/{ref}/prediction-schedules (GET, POST, /preview), workspaces/{id}/prediction-schedules, workspaces/{id}/prediction-recipients, prediction-schedules/{id} (GET, PATCH, DELETE, /run-now, /runs, /link POST|DELETE), prediction-runs/{id} (+ /download). Public: GET /p/{token}.csv.
Roles: members read; editors (non read-only roles) write; demo blocked; link creation is session-only (like shares). SQL sources need the SQL role (checked at create and again at every run against the owner). The owner leaving the workspace pauses the schedule and kills the link.

## Delivery
- Email: one message per recipient; recipients are workspace members with verified address (or any member when the install does not enforce verification); validated at save and at send; caps per schedule (10), per workspace per day (200); CSV attached up to 2 MB, else the mail points to the app page; summary body (rows, matching, change vs last run, new in list).
- Private link: 32 random bytes, hash stored, shown once, rotate/revoke, serves the newest successful result, noindex, no-store, per-IP + per-token + miss rate limits, token redacted from logs (redact.py + nginx no-log location), requires the workspace public-links switch and a public base URL.
- Webhook: new events `prediction.completed` / `prediction.failed`, signed by the existing webhook machinery. Payload: summary + authenticated download URL (the link token is not stored, so it cannot be in the payload).
- Failure: owner mailed once per streak; paused after 10 failures in a row (or at once when the owner is gone).

## Limits
PlanLimits: max_prediction_schedules (3/25/100), max_prediction_rows (10k/200k/1M), max_prediction_runs_per_day (10/200/1000). Install-wide nets: pred_* settings. Retention: files 30 days (the latest result is always kept), history 180 days; purge hourly.

## CSV safety
Text cells / headers starting with = + - @ tab CR get a leading quote; numbers untouched.

## Open questions (decided, flagged to owner)
Webhook carries no private link; email is English only; timezone per schedule (no workspace timezone exists; falls back to workspace.config.timezone then UTC).
