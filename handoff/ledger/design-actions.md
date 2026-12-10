# Design: Actions after prediction (feat/studio-v2-actions)

Market row 9: a prediction without an action does not sell. A rule says "when X happens on this deployment, and the result satisfies Y, send Z to destination D".
Built on the existing event seam (`webhooks.fire_event`, `notifications._fire_webhook`, `pred_schedules.delivery.after_run`); no parallel event bus.

## 1. Concepts

- **Destination** (workspace level, admin writes): where a message goes. Holds the secret part encrypted (`crypto.encrypt`), never returned by the API (only a hint: host, last 4 of chat id).
  Kinds (phase 1): `webhook` (generic, HMAC signed, same envelope and headers as workspace webhooks), `zapier`, `make`, `n8n` (webhook flavours with recipe text and host checks), `slack` (incoming webhook, host `hooks.slack.com`), `telegram` (bot token + chat id; the API host is fixed server side), `email` (workspace members with a verified address only, same rule as scheduled predictions).
- **Rule** (deployment level, editors write): `trigger` + `condition` + `destination_id` + optional message template + cooldown + sample rows.
- **Delivery** (log): one row per attempt series of a rule firing (or a test), with status, attempts, http status, coded error, a small copy of the payload (for retry), `is_test`.

## 2. Triggers

| trigger | fed by | condition (all optional) |
|---|---|---|
| `prediction.completed` | `pred_schedules.delivery.after_run` (with the result table) | `schedule_id`; `column`+`op`+`value`+`min_rows` (rows in the delivered result where the column matches; default no column, `min_rows` 1); e.g. `probability_churn >= 0.7`, 20 rows |
| `drift.alert` | `notifications.notify_drift_alert` -> `fire_event` | `min_psi` |
| `retrain.finished` | `retrain.decision` event | `outcomes` subset of promoted / kept / failed (default all) |
| `deployment.error` | `prediction.failed` and `schedule.failed` events of the deployment | none |

Serving error-rate spikes (live endpoint) are phase 2: there is no event for them yet.

Hook points: `webhooks.fire_event` calls `actions.dispatch.dispatch_event(event, payload)` after the webhook loop for every event that carries `workspace_id` + `deployment_id` (`actions=False` switches it off so a prediction event is never dispatched twice). `after_run` calls `dispatch_prediction(...)` itself (it has the CSV) whether or not the schedule has its own webhook enabled. Dispatch never raises; a failure of an action never fails a run.

## 3. Data model (migration `e4b8d2f6a1c7` on `c5a9e2d7b1f3`, reversible, SQLite + Postgres)

- `action_destinations(id, workspace_id, name, kind, config JSON, url_encrypted Text, secret_encrypted Text, enabled, created_by, created_at, updated_at)`. `config`: telegram `chat_id`; email `user_ids`; `url_hint` (host). Secrets: URL for slack/zapier/make/n8n/webhook (hooks carry tokens), signing secret for webhook, bot token for telegram.
- `action_rules(id, workspace_id, deployment_id, name, trigger, condition JSON, destination_id FK cascade, template Text, sample_rows Int, cooldown_minutes Int, enabled, last_fired_at, last_status, created_by, ...)`.
- `action_deliveries(id, rule_id FK cascade, workspace_id, deployment_id, destination_kind, event, status sent|failed|skipped|retrying, attempts, http_status, error_code, error_params JSON, payload JSON (capped), is_test, created_at, finished_at)`. Pruned after `actions_delivery_retention_days` (30) by the existing purge job.

## 4. Sending

`actions/senders.py`: one function per kind returning `SendResult(ok, http_status, error_code, params, retryable)`.
- every outbound request goes through `security.egress.guarded_http_client` (no redirects, 5 s timeout, private/metadata addresses refused at connect time); the URL is also checked at save (`require_public_destination`);
- 3 attempts, backoff 1 s then 3 s, only for transport errors, 429, 5xx;
- Slack: `{"text": ..., "link_names": 0}` with `& < >` escaped; Telegram: plain text (no parse mode), control chars stripped; email: plain + the existing `mailer.notification_message` (HTML escaped there);
- errors are stored as codes (`action_http_error`, `action_unreachable`, `action_timeout`, `action_blocked`, ...) and never contain the URL or the token (httpx messages and the httpx logger can print them); response bodies are not stored.

Payload envelope (webhook kinds) = the existing one: `{event, delivery_id, fired_at, data}` plus `X-Mlflow-Signature` etc. `data` is compact: title, rule, deployment (id, slug), counts, `matched_rows`, up to `sample_rows` (0-10, default 5) rows with cells cut at 80 chars, `columns`, `link` (app page) and `download_url`; never the full table. Hard cap `actions_max_payload_bytes` (16 KB): the sample is dropped first.

Template: `{{rule}} {{deployment}} {{count}} {{threshold}} {{event}} {{link}} {{summary}}`, 500 characters, unknown field = 422; values are cut at 200 chars, control characters removed, and escaped for the destination.

## 5. Safety and limits

- roles: members read; editors create/change/delete rules and send a rule test; admins create/change/delete destinations and test them; demo accounts blocked on every write (`demo.RESTRICTED_ROUTES`); audit log never stores destination bodies (added to the secret routes).
- caps: plan limits `max_action_rules` / `max_action_destinations` (free 2/2, pro 20/10, team 100/50, only with hosted billing on) and install safety nets `actions_max_rules_per_workspace` 50, `actions_max_destinations_per_workspace` 20; per workspace deliveries per hour `actions_max_deliveries_per_hour` 120 (excess are logged as `skipped` / `action_rate_limited`); per rule 20 per hour; emails per day 100 per workspace; cooldown per rule; test sends rate limited per user (10 / min).
- SSRF as above; redirect following off; hosts: Slack `hooks.slack.com` only, Zapier `hooks.zapier.com`, Make `*.make.com`/`*.integromat.com`, https required except generic webhook and n8n.
- a rule whose destination is deleted is deleted with it (cascade); a rule is not fired on a deployment that is not its own.

## 6. API (`/api/v1`, OpenAPI tag `actions`)

`GET /actions/catalog` (triggers, kinds, operators, placeholders, limits, sample payloads, recipes);
`GET|POST /workspaces/{id}/action-destinations`, `GET|PATCH|DELETE /action-destinations/{id}`, `POST /action-destinations/{id}/test`;
`GET|POST /deployments/{ref}/action-rules`, `GET /workspaces/{id}/action-rules`, `GET|PATCH|DELETE /action-rules/{id}`, `POST /action-rules/{id}/test`;
`GET /action-rules/{id}/deliveries`, `GET /deployments/{ref}/action-deliveries`, `POST /action-deliveries/{id}/retry`.
~30 coded errors (`action_*`) en+es.

## 7. UI

Deployment page, new "Actions" tab: rules list (trigger sentence, destination chip, last result, on/off, test, edit, delete), "New action" wizard in a Dialog (1 trigger -> 2 condition -> 3 destination (pick or add inline for admins, with recipe help) -> 4 message and test -> save), destinations manager card, delivery log with status chip, error text and Retry. Recipe panel for Zapier / Make / n8n: numbered copy-paste steps, sample payload, "send test event". HelpTips: action rule, trigger, condition, destination, signature, template, cooldown. en+es, 375 px (stacked cards, wizard full width).

## 8. Public API, MCP, docs

OpenAPI summaries and examples; MCP `list_action_rules` (read) and `test_action_rule` (confirm). Docs en+es: `guides/deployments/actions-after-prediction` (recipes, HMAC verification in Node/Python/curl, payloads, limits, WhatsApp and shop connectors as phase 2) plus webhooks table update.

## 9. Phase 2 (design notes only)

- WhatsApp: only through the customer's own Twilio or Meta Cloud credentials; business-initiated messages need pre-approved templates and opted-in recipients, so the free-text message of this feature does not fit; will be a destination kind with a template id + variables once we can test against a real account.
- Shopify / WooCommerce / Holded: destination kinds with OAuth or API key (encrypted like the others), mapping of an id column to a customer/order and an action (tag customer, create task/note). Needs an ID-column mapping step in the wizard; use the same dispatcher and delivery log.

## 10. Open questions

- Deployment-level rules only (no workspace-wide rules). Cross-deployment rules later.
- Email is English only like all existing mails.
