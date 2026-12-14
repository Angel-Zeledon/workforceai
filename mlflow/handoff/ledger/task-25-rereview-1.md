# Task 25 re-review, fix round 1 (95a15092..bb68ad70)

Verdict: **Approved.** No open Critical or Important items. Minors below can be ledgered.

Checks run: `pytest services/api/tests/test_email_reset.py` 29 passed; `vitest src/pages/EmailPages.test.tsx` 8 passed; ruff clean on mailer.py, auth.py, drift_monitor.py.

## Original Important items

1. STARTTLS verification: fixed. `mailer.deliver` builds `ssl.create_default_context()` once and passes it to `starttls(context=)` and to `SMTP_SSL(context=)`. `PYCARET_SMTP_SSL` is added. Login over an unencrypted non-loopback connection is refused before any connect. `smtplib` raises `SMTPNotSupportedError` if STARTTLS is not offered, so there is no silent downgrade. Tests assert CERT_REQUIRED, check_hostname, and no connect on plaintext login.
2. Single use: fixed. `reset_password` issues one conditional UPDATE (`token_hash`, `used_at IS NULL`, `expires_at > now`) and proceeds only if `rowcount == 1`.
   - The claim, the password write, the sibling-token invalidation, `_revoke_sessions` and the commit all share one transaction (no commit in between). Any later failure, including the inactive-user path, ends in a rollback, so the token is not burned without a password change.
   - Under Postgres READ COMMITTED the second UPDATE blocks on the row lock, re-evaluates `used_at IS NULL` and matches 0 rows.
   - A two-thread test gives exactly one 204 and one 400.
3. Timing: fixed. The request path is now only validation, the IP limit, the email limit and `add_task`, identical for known and unknown emails. Lookup, write and send run in `_issue_reset`. A test asserts the same callable is scheduled and nothing is written inline.
4. Base URL: fixed.
   - `email_enabled()` needs host and base URL, and the CORS fallback is gone.
   - Prod refuses to boot with SMTP set and no base URL; dev logs a startup warning.
   - The URL validator rejects relative URLs, non-http(s) schemes, query and fragment.
   - Notifications are gated on `email_enabled()`, so no relative links get sent.

## Regression checks

- **Background session lifecycle: OK.**
  - `_issue_reset` opens `with get_session() as db`, which closes on exit and on exception, and never touches the request session.
  - The SMTP send happens after the `with` block, so no DB connection is held during a network call.
  - The whole body is in try/except with `_log.exception`; the logging does not include the email address.
- **Timezones: OK.** The column is `DateTime(timezone=True)`. On Postgres, an aware bind against timestamptz is correct. On SQLite, SQLAlchemy drops tzinfo and writes a fixed-width UTC string, and all writers use UTC `now`, so string comparison matches chronological order. The expiry test passes through the new UPDATE. The removal of `_aware` is safe.
- **Limiter keys: OK.**
  - The email key is derived from the request input only (strip and lower), never from lookup results, and counts the same for unknown and known addresses.
  - The 503 depends only on configuration.
  - The in-memory key contains the raw email but is never logged; Redis hashes it.
  - The IP dependency runs before the handler.
  - Reset-confirm uses its own `reset-confirm` scope.
- **Token scrub on the web: OK.** The token goes into `useState` and `replaceState` drops the query string. The no-external-links finding still holds. The scrub itself is untested (see Minor 3).
- **Drift gate: OK.** The imports exist, and `prev_status` is read before the new row is added. First report, a status change, or a return from "ok" all send. Staying in the same status does not.

## Skipped items

- **#9 reconcile double-fire: parkable.** The race is pre-existing, rare, and the cost is a duplicate email. It must be an explicit ledger entry, not just a line in the report.
- **Referrer-Policy header: parkable.** No external links exist and the token is now scrubbed from the URL, so this is defense in depth.
- **JWT iat vs password_changed_at, and API-key revocation on reset: parkable as a ledgered follow-up.** The copy no longer overpromises. This one needs a product decision, because a reset is the account-compromise recovery path and API keys survive it.
- **Drift end-to-end test: parkable.** The gate is five lines, but it is the one new behavior with no test (see Minor 4).

## Minor / ledger

1. `mailer.shutdown()` permanently shuts the module-level executor. That is fine for a one-lifespan process. A second lifespan in the same process (tests, embedded use) makes every later `send_async` log "could not queue" and drop the mail. Recreate the executor lazily if it is shut down.
2. Reset links over plain `http://` are allowed in prod. Consider requiring https in prod, except loopback, in `_guard_production`.
3. Add a test that the reset page scrubs the token (assert `replaceState` or `location.search` is empty). A page refresh after the scrub shows the "no token" screen, which is acceptable but worth knowing.
4. Add a drift-gate test with two consecutive reports. Also consider sending only on worsening, since severe to moderate also emails.
5. Limiter side effects:
   - Anyone can exhaust a victim's 3-per-hour email budget and delay their legitimate reset.
   - Invalid-token spraying on reset-confirm burns the shared per-IP budget behind a NAT.
   - Both are inherent to the design and acceptable.
6. Unencrypted SMTP without credentials to a remote host is still allowed, so a reset link can go in cleartext. An operator opt-out is fine, but log a warning.
7. `rate_limit_reset_*` set to 0 disables that limit (T37 semantics). Document it.
