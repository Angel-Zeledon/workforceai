# Design: public prediction form (task PUBFORM)

Branch `feat/studio-v2-pubform`, worktree `.worktrees/sv2-pubform`. Builds on the share machinery (`design-share.md`).

## What
From a deployment an editor makes ONE public form (a link). Non-technical people open it on a phone, fill one input per model feature
and press "Predict" ("Predecir"). They see the result in plain words, the 3-5 features that pushed it up or down, and, when the editor
set one, a yes/no decision at a threshold. Branded: title, short description, optional logo, "Made with mlflow" footer.

## Page: server-rendered, no JavaScript (decision)
`GET /f/<token>` renders the form, `POST /f/<token>` (a plain HTML form post, same URL) renders the form again with the result.
Reasons: CSP is `default-src 'none'; img-src 'self'; style-src 'sha256-..'; form-action 'self'` (no script, ever), it works on any phone and
with scripts blocked, no token or session logic reaches the browser, nginx proxies `/f/` like `/s/`. Bilingual (`?lang=` / Accept-Language),
light/dark by `prefers-color-scheme`, 16px inputs (no iOS zoom). `no-store` on every response (a disabled link must die at once).
The JSON twin: `GET /api/v1/public/forms/<token>` (public config) and `POST /api/v1/public/forms/<token>/predict` (same core as the page).

## Data model (migration `c5f1a8d3e7b9`, on `b3e7c1a9d5f2`, the single head)
- `public_forms`: workspace_id, deployment_id (unique, cascade: one form per deployment), created_by, `token_hash` (SHA-256, unique), enabled,
  title, description, logo (bytes <= 200 KB, png/jpeg/webp by magic bytes, never SVG) + logo_type, `fields` JSON, `decision` JSON,
  `meta` JSON (task, classes), predictions_total, last_used_at, token_rotated_at.
- `public_form_usage`: (workspace_id, month) -> count. Per workspace and calendar month (UTC), survives deleting forms (no reset by delete/recreate).
- `fields[]`: `{key:"f0", column, kind: number|choice|yesno|date|text, label, help, hidden, default, options?, integer?, lo?, hi?}`.
  Built at creation from the origin run's dataset and the pipeline's input columns. Numbers: whole-range bounds (observed min/max widened 10x the span).
  Strings with <= 50 distinct values become a choice list (training categories); more become free text (<= 100 chars), no suggestions.
  Hidden fields take the editor's fixed `default` (starts as median / most frequent). Visible fields start empty (nothing from the data is prefilled).

## API (coded errors en+es)
Authenticated (workspace writer = editor; read: any member; demo accounts blocked; create and rotate are session-only, API keys refused):
`GET|POST|PATCH|DELETE /deployments/{id}/form`, `POST /deployments/{id}/form/rotate`, `PUT|DELETE /deployments/{id}/form/logo` (raw body).
The token comes back once (create, rotate); the editor sees counts (total, workspace month vs cap), never the token again.
Workspace switch `public_sharing_enabled` (same as share links) off => forms answer 404 and are disabled.
Public (no auth, no cookies): `/f/<token>` (GET, POST), `/f/<token>/logo`, `/api/v1/public/forms/<token>` (GET), `.../predict` (POST).
Unknown, malformed, disabled, rotated-away or sharing-off token: the identical 404. No CORS headers (the predict-CORS middleware only matches deployment routes).

## Limits
Per IP and per form on predict (10/min/IP/form, 120/min/form), per IP on views (120/min), misses (20/10 min, as shares), per IP images.
Monthly cap per workspace by plan (`max_form_predictions_per_month`: free 300, pro 10 000, team 100 000, self-hosted unlimited) -> 429 `form_monthly_cap_reached`.
One form per deployment, 25 forms per workspace, 80 fields. Inputs validated against the stored schema (type, range, list membership, unknown or
hidden keys refused). Form predictions are not written to PredictionLog and do not touch the deployment's counters (strangers must not skew monitoring);
the form keeps its own count. Logs: the redaction filter now also covers `/f/<token>` and `/api/v1/public/forms/<token>`; nginx `/f/` has no access log.

## Explanation
No local explainer exists in the repo (only global permutation importance). Per-feature what-if (occlusion): score the row once with each
visible feature replaced by its typical value (median / most frequent / training date median), in ONE batch call; the score change is the push
(classification: probability of the predicted class; regression: the estimate). Top 5 with a non-trivial effect, direction up/down, relative strength.
Hidden fields are fixed by the editor and never listed.

## Decision
The model carries no chosen threshold in this codebase, so the editor sets it on the form (binary classification only: class, threshold, yes/no wording).

## Open questions
- Monthly cap overshoots by at most the in-flight requests (check before, count after success).
- Class labels are shown raw (editor-renamed labels not built).
- A rollback of the deployment to a version with other columns turns the form's predictions into a generic failure until the editor recreates it.
