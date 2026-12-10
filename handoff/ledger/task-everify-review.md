# Review: task everify (feat/studio-v2-everify, 4e72d150 + cc4ec29b on 79d112cd)

Security-focused review. Read-only. Diff read via git; focused checks listed per risk.

### Spec Compliance
- Spec compliant, with the Important/Minor items below.
- Cannot verify: light/dark/375px rendering (read code only; screens reuse `FullPageMessage`, full-width buttons, no fixed widths, so fine by reading). Postgres migration not run (no Postgres here); SQL read only.

### Strengths
- Token: `secrets.token_urlsafe(32)`, only SHA-256 stored (unique index), single conditional UPDATE claims it (unused, unexpired, same user, same current address), so replay and concurrent redeem are safe: the loser sees rowcount 0. A new link retires older ones; success retires all open ones. Constant-time compare is not needed because lookup is by hash in the DB.
- Anti pre-hijack design is sound: verify needs the account's own session plus the inbox token; password reset marks verified and revokes sessions and bumps token_version; unverified users cannot mint API keys (gated), so nothing survives a reset.
- Gate is default-deny in `get_current_user`; only `/auth/me`, verify and resend take the allow-unverified variant (grep confirms 3 usages). API-key path goes through the same wrapper, so unverified users' keys are gated too. WS `ws_events` has its own check (4403). Only two `User(` creation sites exist (signup, bootstrap); bootstrap admin is set verified. No CLI or admin-created user path exists, so nobody is locked out.
- Login, refresh and logout take no user dependency, so an unverified user can sign out, refresh and sign in. Correct and needed.
- Links come only from `settings.public_base_url` (validated http(s), rstrip) with no request/Host use; no host-header injection. Tokens never logged (exception type only).
- Signup 202 uniform; bcrypt paid on both paths; mail via BackgroundTask; per-email bucket shared by signup and resend so a 429 leaks nothing. Existing-account owner gets a notice without a token.
- Prod boot guard present in `validate_for_production`; dev warns. Migration: nullable add via batch_alter_table, `COALESCE(created_at, CURRENT_TIMESTAMP)` backfill is valid on both SQLite and Postgres, downgrade symmetrical, single head.
- Web: `/verify-email` behind AuthGate, which carries `pathname+search+hash` in `state.from`; `returnPath` accepts it (path starts with `/`, not a guest path), so the token survives the login redirect. Token scrubbed from URL, ref guard for StrictMode, VerifiedGate keeps the shell from mounting while pending.

### Issues
#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. Branding not "mlflow" in pre-existing user-visible mail (owner wants mlflow everywhere user-facing). Remaining strings:
   - `mailer.py:158` `render_html` default `brand="PyCaret Studio"` (shown in the header of the reset and notification mails; the new mails pass `_BRAND`);
   - `mailer.py:196` subject "Reset your PyCaret Studio password";
   - `mailer.py:197` "...reset the password for your PyCaret Studio account.";
   - `mailer.py:210` default link label "Open in Studio" (notification mails, minor);
   - `mailer.py:110` From fallback `pycaret@localhost` (visible only when SMTP_FROM and username are both unset; dev);
   - web `i18n/locales/en/auth.json:65` "Welcome to PyCaret" and `es/auth.json:65` "Te damos la bienvenida a PyCaret" (setup screen, pre-existing).
   Fix: flip the `render_html` default to `_BRAND`, change the reset subject and intro, and the two locale titles. The implementer deferred this on purpose; it is a one-line-each change and the sign-up flow now mixes brands in the same mailbox.
2. Unverified accounts are never purged. Anyone can register arbitrary addresses (3/h per address, per-IP signup limit), each creating a user plus a personal workspace that persists forever, and the squatted address is blocked for its real owner until they run a password reset (which works, so impact is nuisance and DB growth). Add a retention job or document it as a follow-up.
3. Fail-open when mail breaks: `verification_required()` requires `mailer.email_enabled()`, so if SMTP vars are removed from a running prod (guard only runs at boot), every unverified user becomes ungated. Acceptable for dev; for prod consider gating on the setting alone (the boot guard already guarantees email is configured). Report as a known trade-off if kept.

#### Minor
4. Per-email bucket (3/h) can be burnt by anyone repeatedly posting sign-up for a victim address: it blocks the victim's own sign-up or resend for an hour, and each attempt mails the victim an "account exists" notice (bounded to 3/h). Low impact, noting for the record.
5. Sign-up of a taken address with verification on does not reach the rate-limited mail path when the address is inactive (notice skipped); timing difference is negligible. The residual extra DB writes on the new path (insert, workspace, commit) vs the taken path is a small timing oracle, accepted by the implementer as in T25; fine.
6. Verify and resend share one per-IP bucket (10/h) counting successes too; users behind a shared NAT could exhaust it. Minor.
7. `resend_verification` returns 503 "email is not configured" while a signup 202 always claims a link was sent. Only reachable if email is disabled, in which case gate is off anyway. Fine.
8. Tests: env note. In this worktree `.venv` is required (a system python lacks apscheduler and the engine); see test run below.

### Checks run
- Read the full API diff, migration, `email_verification.py`, mailer diff, web diff (App.tsx, VerifyEmail.tsx, VerifiedGate.tsx, Signup.tsx, AuthGate/returnPath).
- Grep: `CurrentUserAllowUnverified` used on 3 routes only; no other token decode path outside `auth/deps.py`; `User(` created only in signup and setup.
- Tests: see the final summary line below.

### Test run
Ran test_email_verification.py + test_security_auth_sessions.py with the worktree .venv: 51 passed, 48 warnings (alembic path_separator deprecation, pre-existing) in 10m43s. (The system python lacks apscheduler; use the .venv.)

### Verdict
APPROVE with one should-fix (branding strings in reset mail and locale titles) and two follow-ups (purge of unverified accounts, fail-open note). No security blockers.
