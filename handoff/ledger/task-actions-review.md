# Security review: feat/studio-v2-actions (actions commits 53ce447c..ef792a77)

Scope read: actions/{senders,destinations,conditions,dispatch,limits,payload,templating,catalog}.py,
api/actions.py, webhooks.py / pred_schedules hooks, redaction.py, scopes.py, MCP server tools,
plus security/egress.py (the guard it relies on). The branch also contains merged compute-agent and
ONNX-sandbox work; that was not part of this review. Tests not run (read-only).

## What holds up

- SSRF: every send goes through `guarded_http_client(follow_redirects=False)`. The egress transport resolves
  inside `connect_tcp`, refuses if ANY record is private/link-local/metadata (IPv4-mapped/NAT64/6to4 unwrapped)
  and dials the validated IP, so DNS rebinding between check and connect cannot swap the address. No env
  proxies, no unix sockets, redirects are not followed (3xx = failure, not retried). Save time also checks
  (`require_public_destination`, no DNS). Userinfo in URLs rejected.
- Host pinning by kind: slack = hooks.slack.com (https), zapier = hooks.zapier.com, make = *.make.com /
  *.integromat.com, telegram uses the constant api.telegram.org. Only webhook/n8n are open hosts (still guarded).
- Secrets at rest: URL (Slack/Zapier hook URLs are secrets) and Telegram bot token / signing secret are Fernet
  encrypted (`crypto.encrypt`); API returns only a hint (host, last 4 of chat id), signing secret shown once at
  create; `redaction.py` adds the action-destination routes to the secret-body list. Errors never carry the URL
  or the upstream body; httpx/httpcore loggers forced to WARNING (Telegram URL holds the token).
- HMAC: HMAC-SHA256 over the exact raw body bytes sent, hex in `X-Mlflow-Signature` (+ legacy X-PyCaret-*);
  body carries `delivery_id` and `fired_at`; generated secret `whsec_` + token_urlsafe(24).
- Conditions: no eval/query/regex. Closed set of triggers/operators validated on save (`conditions.normalise`),
  evaluated through `pred_schedules.output._compare` (pandas vectorised, `contains` with `regex=False`);
  value type/length bounded; numeric ops on text columns end as a logged skip.
- Templates: only `{{placeholder}}` from a fixed list (unknown = 422), values cleaned (control chars, 200
  chars) and Slack-escaped (`& < >`); message capped 1500; Telegram sent without parse_mode.
- Cross-workspace: rule create/patch checks destination.workspace == deployment.workspace and schedule belongs to
  the deployment; dispatch re-checks `dep.workspace_id == payload.workspace_id` and `dest.workspace_id == rule.workspace_id`;
  email recipients limited to `recipients.eligible` (verified members of the workspace).
- Who may do what: destinations create/patch/delete/test = workspace admin; rules create/patch/delete/test/retry =
  workspace writer (viewers excluded); reads = members. Delivery log API shows message text only, never sample rows.
- Abuse caps: per-rule (20/h) and per-workspace (120/h) delivery caps count sent+failed, daily email cap,
  rule/destination count caps (plan + settings), cooldown, payload cap 16 KB, 5 s timeout, 3 attempts only for
  transport/429/5xx, test/retry rate-limited per user. A failing action never raises into the run/drift/retrain.
- MCP tools are thin proxies of the REST routes with the caller's own token (authz is server-side);
  `test_action_rule` needs `confirm=true`, is marked non-read-only/open-world; list tool strips to non-secret fields.

## MUST

1. Test and retry bypass the kill switches and caps. `dispatch.send_test` (dispatch.py:261) and `dispatch.retry`
   (dispatch.py:282) call `_send` without checking `dest.enabled`, `limits.workspace_hour_exhausted`,
   `limits.rule_hour_exhausted` or `limits.emails_exhausted` (only `_fire`, dispatch.py:129-150, does). Tests are
   also excluded from the counters (`is_test`), and `retry` accepts rows with status `skipped` (rate-limited /
   email-limit rows). Result: any workspace writer can keep sending to a destination an admin just disabled, and
   can send unlimited emails to the destination's recipients (10 requests/min/user x all recipients) past the
   daily email cap, via `POST /action-rules/{id}/test` (api/actions.py:554) or `POST /action-deliveries/{id}/retry`
   (api/actions.py:614). Fix: refuse (409) when the destination is disabled; apply the hourly/email caps to retry
   and to tests of email destinations (or count tests in the email daily cap); do not allow retry of a row skipped
   for a cap.

## SHOULD

1. `sample_rows` defaults to 5 (api/actions.py:106): prediction rows (possible PII) go to third-party JSON
   destinations (Zapier/Make/n8n/webhook) by default, and are stored in `action_deliveries.payload` for 30 days.
   Prefer default 0 with an explicit opt-in, and mention retention in the UI.
2. `deployment.error` payloads include `run.error` (300 chars, payload.py `error_data`): raw upstream error text
   can contain internal hostnames/paths/connection details. Send only `error_code` outward, or sanitise.
3. Template text is not escaped (only values are). An editor can write `<!channel>` / `<!here>` / links in a Slack
   template and mass-ping a channel the admin connected. Escape or strip `<!` in the template for kind=slack.
4. Sending is synchronous with `time.sleep` backoff (senders.py:179): up to ~19 s per delivery, and 50 rules per
   workspace can stall the scheduler/worker thread (and `test_rule`/`retry` request threads) for minutes. Cap total
   dispatch time per event or move delivery to a background job.
5. User-chosen signing secret minimum is 8 characters (destinations.py `action_secret_invalid`). Raise to 16+ or
   always generate. No timestamp header: replay protection relies on receivers checking `fired_at` in the body
   (document it).
6. API keys can create/patch destinations and rules (no SESSION_ONLY override like shares, forms, compute agents).
   A leaked admin-scoped key can add an attacker webhook and exfiltrate prediction samples. Consider SESSION_ONLY
   for destination create/patch, as done for other outbound-secret routes.
7. `skipped` rows are written on every event while a cap is hit (dispatch.py `_fire`), so an event flood grows
   the table until the 30-day purge. Coalesce (one skipped row per rule per hour).
8. Rules can be attached by any workspace writer on any deployment of the workspace (workspace-scoped, consistent
   with schedules) and can target any admin-created destination; make this visible in the UI so admins know
   writers can route data to every destination.

VERDICT: FIX
1. dispatch.py:261/282 and api/actions.py:554/614: send_test/retry must honour `dest.enabled` and the hourly and
   daily-email caps (and refuse retry of cap-skipped rows).
