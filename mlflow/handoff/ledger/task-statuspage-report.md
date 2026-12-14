# WAVE8-STATUSPAGE report (branch feat/studio-v2-statuspage, HEAD 5541de04)

Design note: design-statuspage.md. Built on the existing status page (status_page.py, /status route, 5-min scheduler job) instead of a new one.

## What changed
- Prober (`status_page.py`): components web, api (DB ping; old "database" folded in), predictions (read-only object-store check; the old probe wrote and deleted an object), training (oldest queued job age: >5 min degraded, >15 min down), email (SMTP connect/EHLO/QUIT, no send). Web and email are only listed when configured (public base URL / SMTP host). Probe states up/degraded/down + latency; slow answers become degraded. Fake probes via `PROBES` dict.
- Storage: migration `a7c3e9d1b5f2` (after f1a3c5e7b9d2): `status_samples` gains degraded, latency_ms_sum/max, last_state/last_latency_ms/last_at (current state now persisted, multi-process safe; >15 min old = unknown). Pruning to exactly 90 days on every probe. New tables `status_incidents`, `status_incident_updates`.
- Incidents: `GET/POST /admin/status/incidents`, `POST .../{id}/updates` (superuser only, en+es required, resolve closes, no delete, no LLM). Errors `status_incident_not_found`, `status_incident_already_resolved` (en+es).
- Public: `GET /api/v1/public/status` (adds down, latency_ms, per-day state, incidents; ETag/304, max-age 30), `/status/feed.xml?lang=en|es` (one entry per incident with timeline), 120/min/IP limit as before. Summaries/tags set.
- UI: StatusPage (down state, latency, incidents, JSON + feed links), admin hub "Status page" tab (StatusIncidentsAdmin), links in sidebar footer, mobile user sheet, legal footer (login/signup), marketing site footer (en+es). Docs security/status en+es (+ nav), release-notes entry.
- Tests: services/api/tests/test_public_status.py (rewritten: public endpoints, fake probes, pruning, stale, queue age, no user data, incident permissions/lifecycle/validation/escaping), StatusPage.test.tsx, StatusIncidentsAdmin.test.tsx.

## Submitted, awaiting controller
statuspage-py1 (test_public_status, test_error_codes, test_public_api), statuspage-ci1 (ALL). Nothing run locally; ast.parse check passed.

## Open points / owner decisions
- No built-in demo model exists, so Predictions does not run a prediction; it checks the store and the serving registry only.
- Uptime counts degraded as up (shown amber on the bar).
- Web probe GETs the public base URL from inside the API host; if that host cannot reach its own public URL (hairpin NAT) the Web component will show down: verify after deploy.
- Scheduler still starts the job 5 min after boot; the first page view probes lazily.
- Possible fragile spots for CI: Layout/legal-footer existing tests counting links; test_public_status "stalled" test is partly structural.
