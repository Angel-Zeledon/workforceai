# Task DEMO report: temporary demo accounts ("Try the demo")

Worktree `.worktrees/sv2-demo`, branch `feat/studio-v2-demo` (base `2ac601ea`, then `feat/studio-v2` @ `59ce2e3b` merged in; no migration landed on `feat/studio-v2` after that, up to `079287c4`). Not pushed or merged.

Commits:
- `0a06888e` feat(api): demo accounts (route, one per network, expiry, restrictions, purge, migration, docs).
- `28e71a2e` feat(web,site): Try the demo button, banner, demo-ended screen; landing CTAs.
- `5bd5dfe5` merge of `feat/studio-v2`; demo migration re-chained after `c9a4e1f7b305` (sales_leads).
- `ceb8f5cf` refactor(web): demo helpers moved to `Demo.helpers.ts` (react-refresh lint).

## Migration

`c8f4d2a6e9b1` (`20261122_1200_c8f4d2a6e9b1_demo_accounts.py`), **parent `c9a4e1f7b305`** (sales_leads, itself after `b7d2e9c4a1f8`). `alembic heads` = one head, `c8f4d2a6e9b1`. Adds `users.is_demo` (bool, server default false), `users.demo_expires_at` (tz, indexed), `users.demo_runs_used` (int, default 0) and table `demo_grants` (`id`, `created_at`, `updated_at`, `ip_hash` unique). The test runs upgrade from `c9a4e1f7b305` with an existing user, then downgrade. Two existing tests that pinned the head to an exact id (`test_email_verification`, `test_public_contact`) now assert one head and that their revision is in the chain.

## Design

All policy is in `services/api/pycaret_server/demo.py`.

1. **Endpoint.** `POST /api/v1/auth/demo`, body `{"accept_terms": true}` (same consent rule as sign-up; the web shows the Terms / Privacy links under the button). 404 when `PYCARET_DEMO_ENABLED` is off. Creates `demo-<12 hex>@demo.invalid`, `password_hash = NULL` (no password exists, so none is ever shown; login is impossible), `email_verified_at = now`, terms recorded, `is_demo`, `demo_expires_at = now + TTL`. Own workspace `Demo workspace <hex>` (member `admin`), seeded through the existing `_stage_quickstart` with the `PYCARET_DEMO_TEMPLATE` use-case template (default `churn-prediction`: employee sample, 3 algorithms, preprocessing steps). Nothing is trained. Grant, user, workspace and project land in one commit, then a session. Answer 201: token pair plus `demo: {expires_at, workspace_id, project_id, pipeline_spec_id}`. The refresh session's expiry is capped at the demo's expiry.
2. **One per network.** IP = `ratelimit.client_ip` (socket peer, or the `FORWARDED_FOR_HOPS`-th XFF entry from the right only when `TRUST_FORWARDED_FOR`; IPv6 by /64). Stored as `HMAC-SHA256(jwt_secret, "demo-ip:" + ip)` in `demo_grants`, no address, no user link, so it outlives the purged account. Grant within `DEMO_IP_WINDOW_DAYS` (365) = 409 `{"code": "demo_already_used", "message": "You already used your free demo from this network. Create an account or contact sales to continue."}`. An expired grant is renewed in place; the unique index turns a concurrent same-IP race into 409. Global cap `DEMO_MAX_PER_HOUR` (20) counted from `demo_grants` in the DB (consistent across workers) = 429 `demo_capacity` + `Retry-After`. Plus a per-IP request limit (`limit_by_ip("demo", ...)`, 5/h).
3. **Expiry** = 401 `{"code": "demo_expired", ...}` with `WWW-Authenticate`: bearer and API-key paths (in `get_current_user_allow_unverified`, so `/auth/me` too), login (after the password check; defensive, a demo has no password), refresh (checked before the session's own expiry/revocation, so any tab learns `demo_expired`; the session is revoked), run WebSocket (close 4401, reason `demo_expired`).
4. **Restrictions** = 403 `{"code": "demo_restricted", "message"}`:
   - Route table `RESTRICTED_ROUTES` + prefix `POST /llm/*`, checked in the auth dependency (default-on): API key create, change password, notification prefs, new workspace, workspace/project member invite + role change, connections (create/preview/tables/test), connector data sources and from-connection, secrets, Git repos + publish, LLM settings/test + every `POST /llm/*`, external deployments + rotate key, webhooks (create/patch/test), alert rules, schedules (create/patch/run-now), retrain and drift settings, notebook sessions, billing checkout/portal. A test asserts every listed route exists in the app.
   - Any request body over `DEMO_MAX_UPLOAD_BYTES` (5 MB) by Content-Length; uploaded dataset size and count (`DEMO_MAX_DATASETS` 5, the seeded sample counts) through hooks at the top of `billing.plans.check_dataset_count` / `check_dataset_upload` (covers chunked uploads too).
   - Deployments: only `auth_mode = workspace` (`_validated_auth_mode`); local deployment and test predictions stay.
   - Training: `claim_training` from `dispatch_run` (runs, schedules, retrains), the tune/bag/boost action path and ensembles. Refuses while `DEMO_MAX_CONCURRENT_RUNS` (1) are active (runs queued/running or with active trials, plus in-flight action slot jobs; demo workspaces always reserve an action slot job), then spends `DEMO_MAX_RUNS` (10) with a conditional `UPDATE users SET demo_runs_used = demo_runs_used + 1 WHERE demo_runs_used < max`, committed with the run.
   - Mailer: `send_email` never hands a `.invalid` recipient to SMTP.
5. **Purge.** `system:demo-purge` APScheduler interval job (`DEMO_PURGE_INTERVAL_MINUTES`, 60), registered in the app lifespan even with the demo off. Picks active demos expired more than `DEMO_PURGE_GRACE_DAYS` (3) ago. Per account, own transaction: collect stored objects (`collect_workspace_objects`: uploads, snapshots, pickles, artifacts, plot caches; bundled samples never), delete the workspaces it created (ORM + `ON DELETE CASCADE`), delete the user in a savepoint; on `IntegrityError` (it created rows in someone else's workspace) deactivate + anonymise like `DELETE /auth/me`. Commit, then delete files. Also deletes grants older than the window.
6. **API shape changes.** `UserResponse` gains `is_demo`, `demo_expires_at` (UTC-aware); its `email` and `MemberRead.email` are plain `str` on output (email-validator rejects the reserved `.invalid` TLD; inputs keep `EmailStr`). `/auth/config` gains `demo_enabled`.
7. **Web** (`apps/web`): `components/Demo.tsx` (+ `Demo.helpers.ts`). `DemoStart` on `/login` (secondary button under the form; a featured card at the top with `?demo=1`; never auto-POSTs) and on `/signup` (also on the "sign-up closed" page). Success: tokens stored, lands on the seeded pipeline (`/workspaces/:ws/projects/:p/pipeline-studio/:spec`). 409 `demo_already_used`: server message + Contact sales (`mailto:sales@mlflow.es`, `VITE_SALES_EMAIL`) + Create account only when `allow_public_signup`. Other errors inline. `DemoBanner` in the shell above the top bar: "Demo account — expires in Xh." (minutes under an hour, "has expired" after) from `demo_expires_at`, refreshed every minute, zone-less timestamps read as UTC, link "Contact sales to keep your work.". Auth store: a refresh rejected with `demo_expired` ends the session as `demoExpired`; `/login` then shows "Your demo has ended" with the same CTAs and "Sign in with an existing account". `/auth/demo` is in the client's no-refresh list. Copy in en and es. Light + dark tokens, flex-wrap for 375 px. Not checked in a browser (low-memory machine).
8. **Landing** (`apps/site`, light only): `DEMO_URL = ${APP_URL}/login?demo=1`; "Try the demo" secondary CTA in the hero (next to Contact sales) and "Try the demo first" in pricing.

## Env vars (new)

`PYCARET_DEMO_ENABLED` (false), `PYCARET_DEMO_TTL_HOURS` (24, 1-168), `PYCARET_DEMO_IP_WINDOW_DAYS` (365), `PYCARET_DEMO_MAX_PER_HOUR` (20), `PYCARET_RATE_LIMIT_DEMO_IP` (5) / `PYCARET_RATE_LIMIT_DEMO_WINDOW_SECONDS` (3600), `PYCARET_DEMO_PURGE_GRACE_DAYS` (3), `PYCARET_DEMO_PURGE_INTERVAL_MINUTES` (60), `PYCARET_DEMO_MAX_UPLOAD_BYTES` (5 MiB), `PYCARET_DEMO_MAX_DATASETS` (5), `PYCARET_DEMO_MAX_RUNS` (10), `PYCARET_DEMO_MAX_CONCURRENT_RUNS` (1), `PYCARET_DEMO_TEMPLATE` (`churn-prediction`). Web build: `VITE_SALES_EMAIL` (default `sales@mlflow.es`). Documented in `OPERATIONS.md` § Demo accounts and `.env.example`; `docker-compose.prod.yml` passes `DEMO_ENABLED`, `DEMO_TTL_HOURS`, `DEMO_MAX_PER_HOUR` (prod already trusts XFF with 2 hops). To enable in prod: set `PYCARET_DEMO_ENABLED=true` in `/opt/mlflow-es/.env`, deploy the migration.

## Tests (after the merge, max 2 files at a time)

TDD: `test_demo.py` written first (red on 404 / missing columns), then the implementation.

| Files | Result |
|---|---|
| `test_demo.py` (new, 36): creation + seed + no sync training, terms, disabled = 404, one per IP (409 body), only HMAC stored, untrusted XFF spoofing still 409, trusted 1 and 2 hops, left-prepended spoof 409, IPv6 /64, grant window renewal, global cap 429, per-IP limit, expiry on bearer / `/auth/me` / refresh (twice) / login / API key / WebSocket, session capped at demo expiry, every restriction (20 routes + route-table-exists check), deployment modes, upload cap by Content-Length and by size hook, dataset cap, run budget, one-at-a-time, budget claim, mailer `.invalid`, purge cascade with SQLite `PRAGMA foreign_keys=ON` (user, workspace, data sources, sessions, members gone; upload file deleted; bundled sample kept; grant kept; others untouched; in-grace demo kept), grant forgetting, anonymise fallback, purge job scheduled, migration chain upgrade/downgrade | 36 passed |
| `test_signup.py` + `test_email_verification.py` | 44 passed |
| `test_public_contact.py` + `test_public_api.py` | 522 passed |
| `test_quickstart_sample.py` + `test_use_case_templates.py` | 23 passed |
| `test_security_auth_sessions.py` + `test_billing.py` | 61 passed |
| `test_account.py` + `test_ratelimit.py` | 35 passed |
| web `Demo.test.tsx` (new, 12: hidden when off, click-only start + landing path + tokens stored, secondary vs `?demo=1`, 409 with Contact sales / Create account, no Create account when sign-up closed, 429 inline, `demo_expired` refresh -> `demoExpired`, ended screen + back to sign-in, banner hours / minutes / expired / zone-less UTC, landing fallbacks) + `AuthPages.test.tsx` | 28 passed |
| web `Layout.test.tsx` + `i18n.test.tsx` (en/es parity) | 51 passed |
| web `App.routing.test.tsx` + `state/auth.test.ts` | 86/88; the 2 failures (`legal pages stay readable`, `/workspaces/w1/admin redirects`) are 1 s timeouts under load and pass when re-run alone |
| ruff check + format (touched Python) | clean |
| eslint (touched web files) | clean |
| `npm run typecheck` (web) | only the upstream `RegisteredModelDetail.tsx:555` error below |
| landing `npm ci && typecheck && build` | install + typecheck OK, compile OK; static export fails on upstream MDX `/es/docs/self-hosting/install` ("Unexpected character `/` before local name"), not a file this task touched |

## Concerns / follow-ups

- **Upstream typecheck error (not mine):** `apps/web/src/pages/RegisteredModelDetail.tsx:555` uses `isAdmin` out of scope (`TS2304`), from the `wwgo` merge on `feat/studio-v2`. `npm run typecheck` fails on `feat/studio-v2` itself; my files are clean.
- **Upstream landing build break (not mine):** `next build` stops prerendering `/es/docs/self-hosting/install` (MDX parse error, a `</...` or `<path` style tag in the Spanish D6 page). Hero / Pricing changes compile.
- Rotating `PYCARET_JWT_SECRET` forgets all IP grants (documented).
- Quota checks other than the run budget are read-then-act (like plan quotas): two simultaneous dispatches can both pass the one-at-a-time check.
- A demo invited into a regular workspace by its admin is still route-restricted, but run quotas apply only in demo-owned workspaces.
- Users behind CGNAT / one office IP share one demo (inherent to the owner's rule).
