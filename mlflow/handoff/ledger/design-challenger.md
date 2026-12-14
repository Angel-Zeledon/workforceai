# design: champion / challenger on a deployment (task CHALLENGER)

Branch feat/studio-v2-challenger. One endpoint slug keeps its champion and can hold challengers.

## Model
- `deployment_challengers`: deployment, pipeline, optional registry version/trial/run, `label`, `mode` (`shadow` | `split` | `paused`), `split_percent`, `former_champion`, `dropped_count`.
- `challenger_logs`: one row per request scored by a challenger (`served` true = it answered, false = shadow copy), `request_id` = the champion request's id, latency, status, first 50 predictions.
- In-house actuals did not exist (only external deployments had them): new `POST /deployments/{id}/actuals` stores `meta.actuals{row_index: value}` on the deployment's `PredictionLog`.
- Migration `c1d2e3f4a5b6` on head `b3e7c1a9d5f2` (two tables, reversible, SQLite + Postgres).

## Serving
- Shadow: after a champion answer is committed, a copy goes to a bounded queue (`challenger_shadow_queue_size`, 200) scored by daemon workers (2). Full queue or a request over `challenger_shadow_max_rows` (200) drops the copy and counts it (`dropped_count`, flushed by the worker). Never awaited. Not sent for callers outside the workspace on public routes (no trace rule) nor when a split challenger answered.
- Split: challengers take consecutive slices of [0,100) by creation order. Sticky by `X-Routing-Key` header or `routing_key` body field (sha256(deployment_id:key) -> bucket); without a key, a random draw (seedable in tests). A failing challenger falls back to the champion and logs the error.
- Response `model` block gains `role` (`champion`|`challenger`) and `challenger_id` (hidden from outsiders on public routes).
- All models must share the input columns (set equality, or both without schema): 422 `challenger_schema_mismatch`.

## API (additive)
`GET/POST /deployments/{id}/challengers`, `PATCH/DELETE .../{cid}`, `GET .../comparison?days=`, `POST .../{cid}/promote`, `POST /deployments/{id}/actuals`. Read: workspace member; write: workspace writer (read-only roles 403); demo accounts blocked on create/patch/promote.
- Comparison: per model requests, error rate, p50/p95, agreement with champion (shadow rows, row level; regression counts within 5 %), accuracy (classification) or MAE (regression) on rows with actuals, plus the champion over the same requests and the delta; `enough_actuals` at 30.
- Promote: workspace admin promotes directly; other writers open an `ApprovalWorkflow` (`deployment_challenger` / `promote_challenger`) signed by an admin other than the requester, executed through the existing `/approvals/{id}/execute`. Promotion repoints the deployment (+ registry production version when both are versions of one registered model), restarts `live_since`, and leaves the old champion as a paused `former_champion` challenger: promoting it again is the rollback. The existing `/rollback` route now also accepts such a model (any family). Webhook `deployment.challenger_promoted`.

## Limits
Plan fields `max_challengers` (per deployment) and `max_split_percent` (sum over challengers): free 1/20, pro 3/50, team 10/100, self-hosted unlimited (split always <= 100). 402 `challenger_limit_reached`, `challenger_split_limit`.

## UI
Deployment page tab "Retadores / Challengers": champion + limits, challenger cards (mode, share, pause/promote/remove), comparison table with real-outcome accuracy, add dialog, confirm dialogs, HelpTips (7 terms), en+es, light/dark, scrolls horizontally at 375 px.

## Open questions
- MCP tools for challengers not added (not asked).
- Outcomes are per request_id/row; a batch of one request with many rows needs `index`.
- Promotion deletes the promoted challenger's log (comparison summary goes into the webhook payload).
