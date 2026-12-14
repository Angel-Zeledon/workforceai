# Task 25 report: email (password reset + notifications)

Branch feat/studio-v2-t25 (base bb919be2). No email verification, no social login, no new dependency (stdlib smtplib/email).

## What changed

Backend (services/api/pycaret_server):
- `config.py`: `public_base_url` (PYCARET_PUBLIC_BASE_URL, web-app base for links; falls back to first CORS origin, never the Host header), `password_reset_ttl_minutes` (30). SMTP_* settings already existed; email is enabled iff `smtp_host` is set.
- `mailer.py` (new): `email_enabled`, `deliver` (the single SMTP boundary, faked in tests), `send_email` (never raises), `send_async` (2-thread executor), multipart plain+HTML templates in the Studio look (gradient bar, white card, blue-600 button, Geist stack).
- `notifications.py` (new): per-user prefs, `notify_run_finished(run_id)`, `notify_drift_alert(db, deployment_id, score, status)`. All best-effort.
- `db/models.py`: `PasswordResetToken` (SHA-256 hash only, expires_at, used_at), `NotificationPreference`. Migration `a4e7c2b9d150` (down_revision 3c8f1a9d27b4).
- `api/auth.py`: `POST /auth/forgot-password` (202, identical body for known/unknown, send runs via BackgroundTasks after the response, 503 when SMTP unset), `POST /auth/reset-password` (204; 400 generic on invalid/expired/used), `GET/PUT /auth/me/notifications`; `/auth/config` now returns `email_enabled`.
- Reset tokens: `secrets.token_urlsafe(32)`, single use, 30 min, older outstanding tokens invalidated on new issue and on successful reset, all user sessions revoked on reset, same schema rules as sign-up (min 10, 72-byte bcrypt cap).
- Hooks: `runs/orchestrator.py::_fire_run_event` calls `notify_run_finished` for run.succeeded / run.failed (both terminal paths go through it); `drift_monitor.run_drift_check` calls `notify_drift_alert` when a report is moderate/severe (the existing drift.alert point). Notifies the run creator / deployment creator.

Web (apps/web/src): `pages/ForgotPassword.tsx`, `pages/ResetPassword.tsx` (outside Layout, AuthShell look), routes in `App.tsx`, Login shows "Forgot password?" only when `email_enabled` (otherwise the old admin hint), Notifications card (Switch primitive) in `AccountSettings.tsx`, endpoints/types.

## Decisions
- Preference defaults: run failed ON; run finished and drift alert OFF (no routine-success mail by default).
- Rate limiting: NOT implemented; `# TODO(task-37): apply auth rate limiter` at the forgot-password route.
- Timing: unknown-email path skips the DB write/commit and mail; both schedule one background task. A residual few-ms difference (one commit) remains; mail latency itself is off-thread.
- forgot-password returns 503 when SMTP is unset (reveals nothing about accounts); the web hides the link anyway.
- Audit middleware already scrubs `token` and `new_password`.

## Tests
- API result: test_email_reset + test_account + test_signup = 51 passed (one existing exact-dict config assertion in test_signup updated for email_enabled).
- API: `services/api/tests/test_email_reset.py` (15 tests: disabled without host, config flag, generic response for unknown email, multipart message, full reset + login + old sessions revoked, single use, hashed storage, expiry, newer token invalidates older, password rules incl. 72 bytes without consuming token, send failure does not break response, prefs defaults/update, run notifications respect prefs, never raise / off without SMTP, drift alert respects prefs).
- Web: `EmailPages.test.tsx` (8), plus 2 new in `AccountSettings.test.tsx`; AuthPages and AccountSettings suites still green (32 passed across the 3 files).
- typecheck clean; eslint clean on changed files; ruff check + format clean on changed Python files.

## Release notes text
ADDED: Password reset by email. When PYCARET_SMTP_HOST is set, "Forgot password?" on the sign-in page emails a single-use link (30 minutes, stored hashed, older links invalidated, all sessions revoked after reset). New settings PYCARET_PUBLIC_BASE_URL and PYCARET_PASSWORD_RESET_TTL_MINUTES.
ADDED: Email notifications with per-user preferences (run failed on by default, run finished and drift alert opt-in) under Account > Notifications; GET/PUT /auth/me/notifications.
ADDED: Alembic a4e7c2b9d150 (password_reset_tokens, notification_preferences). GET /auth/config now returns email_enabled.

## Concerns
- No rate limiter on forgot-password until Task 37 lands (TODO marked).
- Drift emails go to the deployment creator only; run emails to the run creator only (no workspace-admin fan-out).
- Link base falls back to the first CORS origin when PUBLIC_BASE_URL is unset; operators must set it in prod.
- Migration verified only via alembic heads (single head a4e7c2b9d150) and create_all in tests.

## Fix round 1

Step 0: merged Task 37 (28bf2800, --no-ff, merge 95a15092). Conflicts in auth.py imports and AccountSettings.tsx layout resolved (Notifications card placed in the right column under Theme). Alembic still a single head a4e7c2b9d150.

Fixed:
1. STARTTLS now uses `ssl.create_default_context()` (CERT_REQUIRED, hostname check). New `PYCARET_SMTP_SSL` for implicit TLS (SMTP_SSL with the same context). SMTP login over an unencrypted non-loopback connection is refused. Tests assert the context passed to starttls / SMTP_SSL and the plaintext-login refusal.
2. Single use: token consumed by one conditional UPDATE (used_at IS NULL AND expires_at > now), proceed only if rowcount == 1; later failures roll the claim back. Two-thread test: exactly one 204 and one 400.
3. Timing: forgot-password returns the same 202 without any per-account work; lookup, token write (own session) and send all run in one background task `_issue_reset`. `_noop` and the dummy hash removed. Tests: both emails schedule the same callable with nothing written on the request path; responses identical.
4. Base URL: no CORS fallback. `email_enabled()` needs smtp_host AND public_base_url; prod refuses to boot with SMTP but no PYCARET_PUBLIC_BASE_URL; dev logs a startup warning (email disabled). The URL must be absolute http(s) without query/fragment (trailing slash stripped). Tests for prod refusal, dev boot, URL validation, disabled config/503.
5. Task 37 limiter applied: forgot-password gets per-IP (scope reset) + per-email; reset-password per-IP (scope reset-confirm). New settings rate_limit_reset_ip=5, rate_limit_reset_email=3, rate_limit_reset_window_seconds=3600. TODO removed. 429 test covers email, IP and confirm.
6. Minors: #5 subject whitespace normalised (+test); #6 ResetPassword keeps the token in state and scrubs the URL via replaceState; #7 copy no longer claims "signed out everywhere"; #8 drift email only when status changes from the previous report; #10 added tests for the `_fire_run_event` hook (succeeded/failed only) and HTML escaping of experiment names; #11 ttl bounded 5..1440; #12 executor shutdown(cancel_futures) on app shutdown and send-failure logs the exception type only; #13 expired token rows older than a day are deleted when a new token is issued.

Skipped:
- #9 (reconcile_run_status duplicate fires): pre-existing orchestrator race, needs a conditional status UPDATE in orchestrator code; ledger it.
- #6 Referrer-Policy header in nginx: infra change outside this task's scope.
- #7 follow-up (JWT iat vs password_changed_at, API-key revocation on reset): needs product decision, follow-up.
- #10 real-Deployment run_drift_check integration test: needs 100+ prediction logs fixture; the status-change gate is simple but untested end-to-end.
