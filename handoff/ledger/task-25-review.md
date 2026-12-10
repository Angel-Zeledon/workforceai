# Task 25 review: email (password reset + notification preferences)

Reviewed: review-bb919be2..2227b1cf.diff (single commit 2227b1cf, 21 files), read in three passes (web, server, tests). Focused checks outside the diff are listed under "Checks run".

### Spec Compliance
- ✅ Spec compliant. All items are present:
  - SMTP settings: email is on only when `smtp_host` is set (`mailer.py:26`).
  - The email has a plain-text part and an HTML part in the Studio look (`mailer.py:82-117`).
  - Sign-up does not send or require email verification.
  - The reset token is single use, lasts 30 minutes and is stored only as a SHA-256 hash.
  - The response body and status are the same for known and unknown emails.
  - Per-user switches cover run finished, run failed and drift alert.
  - The forgot-password and reset-password pages sit outside the authed layout.
  - A Notifications card was added to `/account`.
  - Tests use a fake SMTP.
  - Rate limiting is deferred to Task 37 under a `TODO(task-37)`. The controller ruled this expected, so it is not a gap.
- ⚠️ Cannot verify from the diff:
  - Migration `a4e7c2b9d150` was only checked for chain shape (see Checks run). It was never run against Postgres.
  - The claims that typecheck, eslint and ruff are clean are not checked here.
  - The "single use" and "does not reveal whether an email exists" properties hold only for single requests in sequence. Concurrency (I-2) and timing (I-3) break them.

### Strengths
- Token handling is sound. The token comes from `secrets.token_urlsafe(32)` (256 bits). Only `sha256` hex is stored, under a unique index. Lookup goes through the hash, so a timing-safe compare is not needed.
- Expiry is compared tz-aware (`_aware`). Older outstanding tokens are invalidated when a new one is issued and again after a reset. Refresh sessions are revoked after a reset.
- Password rules are reused from sign-up: minimum 10 characters, `_check_bcrypt_len` for the 72-byte cap, and a 422 that does not consume the token. A test covers all of this.
- The reset link is never built from the Host header.
- The forgot-password response is the same `202 {detail}` in both cases. Mail goes out through `BackgroundTasks` after the response. A send failure is swallowed and logged without credentials.
- HTML templates escape every interpolated value (`html.escape` on heading, paragraphs, URL with `quote=True`). Experiment names and deployment slugs therefore cannot inject markup.
- The recipient is always the DB email of the run or deployment creator. It is never request input, so there is no recipient-header injection. CR/LF in a Subject makes `EmailMessage` raise rather than inject (verified, see Checks run).
- Notifications are fully best-effort. Notification code catches its own exceptions and sends mail on its own executor, so a mail problem cannot affect a run.
- The cancelled path fires `run.cancelled`, which the hook ignores, and `notify_run_finished` re-checks `run.status`.
- Preference routes use `CurrentUser` and `user.id` only, so there is no IDOR path. The defaults are sensible (only "run failed" is on).
- On the web side:
  - The pages are public and outside `<Layout>`.
  - "Forgot password?" appears only when `email_enabled` is true, and both cases are tested.
  - Errors go through `errorMessage`.
  - Client-side byte counting matches the server's 72-byte rule.
  - The reset page has no external links. Its only links are the internal `/forgot-password` and `/login`, and AuthShell has none.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)

1. **STARTTLS does not verify the server certificate.** `services/api/pycaret_server/mailer.py:43`.
   - What is wrong: `s.starttls()` is called with no context. On this interpreter (3.12.10), smtplib then falls back to `ssl._create_stdlib_context()`, which uses CERT_NONE and does no hostname check (verified with `inspect.getsource(smtplib.SMTP.starttls)`).
   - Why it matters: Anyone on the path between the server and the relay can complete the TLS handshake. They then capture `PYCARET_SMTP_PASSWORD` from `s.login` and every reset link in transit, and a reset link means account takeover.
   - Fix:
     - Use `s.starttls(context=ssl.create_default_context())`.
     - Optionally add `PYCARET_SMTP_SSL` (implicit TLS on 465 via `smtplib.SMTP_SSL(..., context=ssl.create_default_context())`).
     - Refuse `s.login` when `smtp_use_tls` is false, unless the host is loopback.
     - Add a unit test that asserts a verifying context is passed. Monkeypatch `smtplib.SMTP` and capture the starttls kwargs.

2. **Two concurrent resets with the same token both succeed, so the token is not truly single use.** `services/api/pycaret_server/api/auth.py:578-595`.
   - What is wrong: `reset_password` reads the token row, checks `used_at is None` in Python, then sets the password and `used_at` through the ORM unit of work. Nothing makes the check and the update atomic. Two requests can both pass the check at line 581 and both commit:
     - On SQLite, the writes run one after the other and the last one wins.
     - On Postgres READ COMMITTED, the second UPDATE-by-PK waits and then applies.
   - Why it matters: Both calls return 204 and leave two different passwords, last write wins. That breaks the guarantee the brief asks for.
   - Fix: Claim the token atomically before touching the password, then proceed only if exactly one row matched:
     ```python
     claimed = db.execute(
         update(PasswordResetToken)
         .where(PasswordResetToken.token_hash == h,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now)
         .values(used_at=now)
     ).rowcount
     if claimed != 1: raise invalid
     ```
     Then load the user, set the password, invalidate the remaining tokens, revoke sessions and commit. `SELECT ... FOR UPDATE` (`with_for_update()`) is an alternative on Postgres. Add a test that runs two threads with the same token and asserts exactly one 204.

3. **Account enumeration by timing: only the known-email path does the database write and commit.** `services/api/pycaret_server/api/auth.py:540-566`.
   - What is wrong: For an unknown email, the handler returns right after one SELECT. For a known email, it also runs a second SELECT (outstanding tokens), dirties the rows, does an INSERT and a COMMIT before responding.
   - Why it matters:
     - A commit costs an fsync on SQLite and a round trip plus WAL flush on Postgres, typically 1-20 ms.
     - The difference is easy to measure with a few dozen samples per address. Until Task 37 lands, nothing limits the sampling, and even then per-IP limits slow it down without closing the channel.
     - The brief requires that responses "do not reveal whether an email exists". The dummy `_hash_reset_token(token)` at line 542 does not offset this, because it costs microseconds.
     - Rated Important rather than Critical: the leak is account existence, and the rate limiter is coming.
   - Fix: Make the request path identical for every input by moving all per-account work off the request:
     - The handler only validates the payload and calls `background.add_task(_issue_reset, email)`, then returns the generic 202.
     - `_issue_reset` opens its own session (`with get_session() as db:`). It looks up the user, invalidates old tokens, inserts the new one, commits and sends. Every branch is wrapped in try/except with logging.
     - Drop `_noop` and the dummy hash.
     - Keep the existing test that compares known and unknown responses. Add a test that the unknown path schedules the same callable.

4. **The reset link base silently falls back to the first CORS origin, or to an empty string.** `services/api/pycaret_server/mailer.py:31-35`, `services/api/pycaret_server/config.py:180`.
   - What is wrong: `cors_origins` is a list of allowed API callers, not "the web app". Its default is `http://localhost:3020`.
   - Why it matters:
     - **Production with defaults:** the emails carry `http://localhost:3020/reset-password?token=...`, so every reset link is broken.
     - **First origin is a different site:** if an operator lists a marketing, staging or partner origin first, live reset tokens are delivered to that origin's `/reset-password` page and its logs.
     - **Empty list:** the link becomes the relative `/reset-password?token=...`.
     - The behavior is never surfaced to the operator.
   - Fix:
     - Treat a missing `public_base_url` as "account email unavailable": `email_enabled()` returns `smtp_host and public_base_url`.
     - In `_guard_production`, add a problem when `smtp_host` is set and `public_base_url` is unset.
     - In dev, log one startup warning and use the first origin only when `environment != "prod"`.
     - Validate that `public_base_url` is an absolute `http(s)` URL with no query or fragment.
     - Add tests for prod + SMTP without a base URL (refuse to boot) and dev without a base URL (warning plus fallback).

#### Minor (Nice to Have)

5. **A CR/LF in an experiment name silently drops the notification.** `services/api/pycaret_server/notifications.py:81,86,122`.
   - `ExperimentCreate.name` only limits length (`schemas.py:170`). A name with a newline makes `msg["Subject"] = ...` raise `ValueError`, which `send_email` swallows (`mailer.py:64`).
   - This is not an injection, but the mail is lost with only a log line.
   - Fix: normalize headers in `send_email` with `subject = " ".join(subject.split())[:200]`.

6. **The reset token stays in the URL, browser history and web-server access logs, and no Referrer-Policy is set.** `apps/web/src/pages/ResetPassword.tsx:18`.
   - No external links exist today (checked), and the token is single use and lasts 30 minutes, so the risk is low.
   - Fix: after reading the token, call `window.history.replaceState(null, '', '/reset-password')` and keep the token in state.
   - Also add `<meta name="referrer" content="no-referrer">` or `Referrer-Policy: no-referrer` in the nginx config, so a future external link cannot leak it.

7. **"Signed out everywhere" overpromises.** `apps/web/src/pages/ResetPassword.tsx:56-57`, `services/api/pycaret_server/api/auth.py:594`.
   - Only refresh sessions are revoked. Access JWTs are not bound to a session (`auth/deps.py` only decodes them), so they stay valid for up to `access_token_ttl_minutes` (60). API keys are not revoked either.
   - change-password behaves the same way, so this is not new to this task.
   - Fix: say "Other sessions will be signed out within the hour" in the copy. Or, better, add a `password_changed_at` check against JWT `iat` in a follow-up. Also decide whether a reset should revoke API keys, since a reset is the account-compromise recovery path.

8. **Drift emails have no cooldown.** `services/api/pycaret_server/drift_monitor.py:146-148`.
   - `run_drift_check` runs on a schedule (`scheduler.py:148`), so a deployment that stays moderate or severe emails its creator on every tick.
   - Fix: send only when the status worsens or changes since the last report, or apply a per-deployment cooldown such as 24 hours.

9. **The pre-existing reconcile race now duplicates emails.** `services/api/pycaret_server/runs/orchestrator.py:1021,1089`.
   - Two trial workers can run `reconcile_run_status` at the same time. Both see a non-terminal run, and both fire `run.{status}`, which now also sends two emails.
   - The race is not new, but its impact is now visible to users.
   - Fix (or ledger it): use a conditional `UPDATE runs SET status=... WHERE status NOT IN terminal` and fire only when rowcount is 1.

10. **Tests miss the integration points.** `services/api/tests/test_email_reset.py:290-317`.
    - The drift test replaces `db.get` with a fake `_Dep`, so it never runs the `run_drift_check` hook.
    - Nothing tests that `_fire_run_event` calls `notify_run_finished` on succeeded and failed but not on cancelled.
    - Nothing asserts that a `<script>` or `&` in an experiment name comes out escaped in the HTML part.
    - There is no concurrency test for item 2.
    - Fix: add these tests. Use a real Deployment row, and call `_fire_run_event` directly for each event type.

11. **`password_reset_ttl_minutes` has no bounds.** `services/api/pycaret_server/config.py:182`.
    - A value of 0 or 100000 is accepted.
    - Fix: `Field(default=30, ge=5, le=1440)`.

12. **Mail executor details.** `services/api/pycaret_server/mailer.py:21,64`.
    - The executor's worker threads are non-daemon and its queue is unbounded. At shutdown the process waits for queued sends, up to the 10 s timeout each.
    - `SMTPRecipientsRefused` messages put recipient addresses into the logs through `_log.exception`.
    - Fix: call `shutdown(wait=False, cancel_futures=True)` on app shutdown. Log `type(exc).__name__` plus the subject instead of the full exception, or treat these logs as PII.

13. **Spent reset-token rows are never purged.**
    - Add a cleanup of rows past `expires_at + 1 day` to an existing scheduler or retention job.

### Checks run
- `uv run --package pycaret-server pytest services/api/tests/test_email_reset.py -q`: 15 passed, 14 warnings.
  - All 14 warnings are Alembic `path_separator` DeprecationWarnings from the shared config, not from this task.
- Migration chain: `a4e7c2b9d150` is the only revision with `down_revision = "3c8f1a9d27b4"`, and no revision descends from it. That gives a single head, a4e7c2b9d150, off 3c8f1a9d27b4. Its index and unique flags match the models.
- Stdlib behavior on 3.12.10:
  - `smtplib.SMTP.starttls` uses `ssl._create_stdlib_context()` when no context is passed (basis for I-1).
  - `EmailMessage` raises `ValueError` on CR/LF in a header (basis for M-5).
- Terminal paths in the orchestrator (`orchestrator.py:367/377/387/1089`): cancelled fires `run.cancelled`, which the hook ignores. The `reconcile_run_status` early return at line 1021 stops repeat fires in sequence but not in concurrent calls (M-9).
- Audit scrubbing: `audit.py:65,71` scrub `token` and `new_password`, as the report says.
- Access-token binding: `auth/deps.py` only decodes the JWT with no session check, and the TTL is 60 minutes (M-7).
- Web: neither `Login.tsx` AuthShell nor `ResetPassword.tsx` has an external link. The `/runs/:runId` and `/deployments/:deploymentId` routes exist, so the links in notification emails resolve.

### Assessment
**Task quality:** Needs fixes (Changes requested)
**Reasoning:** The features are complete and the token storage, templates and authorization are done well. Four security defects remain before merge:
- STARTTLS does not verify the certificate (I-1).
- Concurrent resets break single use (I-2).
- The known-email commit is a timing leak (I-3).
- The link base can silently go to the wrong origin (I-4).

Each fix is small and local.
