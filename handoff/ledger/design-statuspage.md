# Design: public status page (WAVE8-STATUSPAGE)

## What already exists (built on, not replaced)
`status_page.py` + `api/public_status.py` + `StatusPage.tsx` + APScheduler job `system:status-probe` (5 min):
daily aggregate rows in `status_samples` (checks/failures), 4 components (api, database, predictions, training),
`GET /api/v1/public/status`, an Atom feed of "days with failed checks", SPA route `/status`. Gaps vs the brief:
no Web/Email components, boolean up/down only (no degraded, no latency), the predictions probe writes and deletes
an object (creates data), the "current" state lives in process memory, retention is "90+5 days", incidents are
inferred from failed days (no human message, no es), no footer/site links, no admin surface.

## How real businesses do it (Statuspage, Instatus, Stripe status)
Per-component state (operational / degraded / outage), 90-day daily bars with uptime %, a short human incident
timeline (investigating -> identified -> monitoring -> resolved), JSON + RSS/Atom, static-cacheable, no login.
Buyers evaluating a license read it as a trust signal: honest numbers, plain words.

## What we build
1. Prober (existing scheduler job, every 5 min, runs once at start). Probes are read-only and create no user data:
   - api: DB ping (`SELECT 1`); degraded if > 1 s.
   - web: GET of the public base URL (3 s timeout); skipped (not listed) when no public URL is configured.
   - predictions: object store `exists()` on a fixed key (read-only) and the serving registry importable; degraded > 2 s.
     (No built-in demo model exists, so no prediction is run.)
   - training: queue depth and age of the oldest `queued` job: < 5 min up, < 15 min degraded, else down.
   - email: SMTP connect + EHLO + QUIT (no send, no login); skipped when SMTP is not configured; degraded > 5 s.
   Each probe returns up/degraded/down (bool accepted) and its latency is measured by the runner.
   `PROBES` is a module dict so tests inject fakes.
2. Storage: `status_samples` gets `degraded`, `latency_ms_sum`, `latency_ms_max`, `last_state`, `last_latency_ms`,
   `last_at` (one row per component per UTC day, so the table stays at ~450 rows). Current state is read from the
   newest `last_at` (multi-process safe); older than 15 min = "unknown" (prober stalled). Rows older than 90 days
   are deleted on every probe. Uptime % = share of checks that were not "down" (degraded counts as up, shown
   separately on the bar). Components with no samples are not listed.
3. Incidents: tables `status_incidents` (title en/es, impact minor|major, components, status, resolved_at) and
   `status_incident_updates` (status, message en/es, timestamp). Admin REST (superuser only, `admin` scope):
   `GET/POST /admin/status/incidents`, `POST /admin/status/incidents/{id}/updates` (status `resolved` closes it).
   Both languages are required; plain text only; no LLM; no delete (public record).
4. Public: `GET /api/v1/public/status` (JSON, now with `down`, `latency_ms`, per-day `state`, `incidents`), `ETag` +
   `Cache-Control: public, max-age=30`, `GET /api/v1/public/status/feed.xml?lang=en|es` (Atom, one entry per incident
   with its update timeline). Same IP rate limit as other public routes (120/min). No personal data: component ids,
   percentages, latencies, incident text written by an admin.
5. UI: `/status` page shows overall banner, components (state, latency, 90-day bars, uptime %), recent incidents
   (30 days; language follows the UI), feed link. Admin hub gets a "Status" tab to post and resolve incidents.
   Links: sidebar footer and mobile user sheet ("Service status"), the login page, and the marketing site footer.

## What we do not build
Subscriptions/email notifications, SLA credits, per-region probes, scheduled maintenance, incident deletion,
automatic incidents (the bars already show failures; a human writes the message), LLM text.
