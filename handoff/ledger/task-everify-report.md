# Task everify report: email verification before public sign-up

Worktree `.worktrees/sv2-everify`, branch `feat/studio-v2-everify`, base `79d112cd`. Not pushed or merged.

Commits:
- `4e72d150` feat(api): verification, gate, security notices, migration, docs.
- `cc4ec29b` feat(web): verify-email flow, check-inbox gate, resend cooldown.

## Migration

`b7d2e9c4a1f8` (`20261121_1000_b7d2e9c4a1f8_email_verification.py`), parent `e3b9d4f7a2c6` (the single head at base). `alembic heads` = one head, `b7d2e9c4a1f8`. Adds `users.email_verified_at` (nullable, tz) and the table `email_verification_tokens` (user_id FK cascade, email, token_hash unique, expires_at, used_at). The upgrade sets `email_verified_at = COALESCE(created_at, now)` for every existing user, the bootstrap admin included. The test runs the real chain: upgrade, backfill, downgrade.

## Design decisions

1. **Token.** `secrets.token_urlsafe(32)`. The database stores only its SHA-256, plus the address the link was sent to. A link is valid for 24 h (`PYCARET_EMAIL_VERIFICATION_TTL_HOURS`, range 1 to 168). One conditional UPDATE claims the token: unused, unexpired, same user and same current address. A new link invalidates the older ones. Spent rows older than a day are purged when a new link is issued. Same pattern as the password reset tokens.
2. **Verification needs the account's own session as well as the token.** `POST /auth/verify-email` takes `CurrentUserAllowUnverified`. Without this, there is a pre-registration hijack:
   - an attacker signs up with the victim's address and the attacker's password;
   - the victim later clicks a verification link (from a repeat sign-up or a resend);
   - the attacker now holds a verified account and could mint API keys, which survive a reset.

   With the session requirement, only someone who has both the password and the inbox can verify. The real owner of the address uses password reset instead. A completed reset now marks the address verified, revokes every session and bumps the token version. An unverified account cannot create API keys, so nothing survives the reset. On the web, `/verify-email` sits behind `<AuthGate>`: a signed-out visitor signs in and comes back to the same URL with the token, because AuthGate already carries `from`.
3. **Gating** (item 2). It sits in the one dependency every protected route already uses. `get_current_user` now wraps the new `get_current_user_allow_unverified` and raises `403 {"detail": {"code": "email_unverified", "message": ...}}`. I picked this because it is default-deny: a new route is gated without anyone opting in. Only three routes take the unverified variant: `GET /auth/me`, `POST /auth/verify-email` and `POST /auth/resend-verification`. Login, refresh, logout, config, forgot and reset never needed a user. The run-events WebSocket does its own check and closes with 4403. API-key requests go through the same wrapper. Verified users and the backfilled existing users are unaffected. The change touches only the end of `auth/deps.py`, so merging with DEVAPI's scope work should be easy.
4. **When verification is enforced.** `PYCARET_REQUIRE_EMAIL_VERIFICATION` is a tri-state; unset follows `PYCARET_ALLOW_PUBLIC_SIGNUP`. It is enforced only while account email works (`smtp_host` + `public_base_url`):
   - prod refuses to boot when it is on and email is not configured;
   - dev logs a startup warning and does not gate.

   An empty compose value counts as unset. Today's prod has sign-up off, so it is unaffected.
5. **AU-6 revisited (cheap, done).** With verification on, `POST /auth/signup` answers `202 {"detail", "verification_required": true}` with no tokens, the same for a new and a taken address:
   - both paths pay one bcrypt hash;
   - mail goes out in a BackgroundTask after the response;
   - the owner of a taken address gets a "someone tried to sign up" notice with sign-in and reset links, but no verification token;
   - one per-email bucket (`verify-mail:<email>`, `PYCARET_RATE_LIMIT_VERIFY_EMAIL`=3 per hour) is shared by sign-up and resend, so a 429 reveals nothing either.

   With verification off, the old 201 token pair / 409 contract stands, so existing tests and installs are unchanged. The web follows a 202 with `/auth/login` using the password just chosen. That adds no enumeration oracle, because login already answers 401 without telling the cases apart. If that login fails, the web shows a generic "Check your inbox" page.
6. **Resend** is signed-in only (`POST /auth/resend-verification`, no body), so nobody can aim it at someone else's address. It always returns 202 with a generic body and sends nothing to already-verified users. It is rate limited per IP (`PYCARET_RATE_LIMIT_VERIFY_IP`=10 per hour, scope `verify`, shared with verify) and per email, and returns 503 when email is off.
7. **Email change (item 3): skipped.** The email cannot be changed today: `PATCH /auth/me` updates the display name only and admin routes do not touch it. Tokens are already bound to the address, so a future change-email flow can reuse `send_verification` and `consume`.
8. **Security notice (item 4).** "Your mlflow password was changed" is sent via `send_async` after change-password and reset-password. It includes the time in UTC, the session and API-key note, and a forgot-password link. It is never sent with secrets in it.
9. **Templates (item 5).** They live in `mailer.py`: `verification_message`, `account_exists_message`, `password_changed_message`, each plain text plus HTML through `render_html`. Links are built from `PYCARET_PUBLIC_BASE_URL` only. Tokens are never logged: failures log the exception type, and a test checks that neither the token nor the link appears in the captured logs.
10. **SMTP TLS (item 8).** The mailer already supported both modes and verifies certificates in both: `PYCARET_SMTP_SSL=true` for implicit TLS (465) and `PYCARET_SMTP_USE_TLS=true` for STARTTLS (587), both in T25. No mailer transport change was needed. The setup is documented with a Hostinger example.
11. **Branding (coordinator).** New emails, subjects and web screens say "mlflow". `render_html` got a `brand` parameter whose default stays "PyCaret Studio", so the existing reset and notification mails keep their wording until a branding pass. New `PYCARET_SMTP_FROM_NAME` (default `mlflow`) is added in front of a bare `SMTP_FROM`, which affects every mail's From display name. A From that already has a name is kept. No code identifiers were renamed.

## Env vars (new)

`PYCARET_REQUIRE_EMAIL_VERIFICATION` (unset = follow sign-up), `PYCARET_EMAIL_VERIFICATION_TTL_HOURS` (24), `PYCARET_RATE_LIMIT_VERIFY_IP` (10), `PYCARET_RATE_LIMIT_VERIFY_EMAIL` (3), `PYCARET_RATE_LIMIT_VERIFY_WINDOW_SECONDS` (3600), `PYCARET_SMTP_FROM_NAME` (`mlflow`). Existing: `PYCARET_SMTP_HOST/PORT/SSL/USE_TLS/USERNAME/PASSWORD/FROM`, `PYCARET_PUBLIC_BASE_URL`. `infra/docker/docker-compose.prod.yml` now passes the SMTP variables, `PYCARET_ALLOW_PUBLIC_SIGNUP` and the verification flag through, with safe empty defaults. `.env.example` is updated.

Hostinger: `PYCARET_SMTP_HOST=smtp.hostinger.com`, then either `PORT=465` + `SSL=true`, or `PORT=587` + `SSL=false` + `USE_TLS=true`. Details in `OPERATIONS.md` § Email (SMTP).

## API surface

- `POST /auth/signup`: 202 pending while verification is on (201 otherwise).
- `POST /auth/verify-email {token}`: signed in, 200 `{"verified": true}` or 400.
- `POST /auth/resend-verification`: signed in, 202, 429 or 503.
- `GET /auth/me`: adds `email_verified_at` and `email_verification_pending`.
- `GET /auth/config`: adds `email_verification_required`.
- Every other authenticated route: 403 `email_unverified` for pending users.

## Web

- `components/VerifiedGate.tsx` wraps `<Layout>` inside `<AuthGate>`. It shares the `['auth','me']` query. A pending user sees only the "Check your inbox" screen: resend with a 60 s cooldown that honours `Retry-After` on a 429, "I've verified my email" (refetches `me`), and Sign out.
- `pages/VerifyEmail.tsx` has `VerifyEmail` (`/verify-email`), `VerifyEmailPending` and `CheckInbox`. `VerifyEmail` redeems the token once (a ref guard, StrictMode-safe), scrubs it from the URL, invalidates `me` and redirects to `/`. An invalid link gets an explanation and a resend button; a missing token gets its own message.
- `Signup.tsx` handles the 202 answer.
- Copy is in en and es (`auth.verify.*`). The screens use the existing `FullPageMessage` card, so they work in light and dark and at 375px. I did not check them in a browser, because the machine is low on memory.

## Tests run (max 2 files at a time)

| Files | Result |
|---|---|
| `test_email_verification.py` (new, 28 tests) | 26 passed, then the 2 branding tests added later passed |
| `test_email_reset.py` + `test_signup.py` | 47 passed |
| `test_account.py` + `test_security_auth_sessions.py` | 43 passed |
| `test_ratelimit.py` + `test_security_audit_secrets.py` | 44 passed |
| web `VerifyEmail.test.tsx` (new, 11) + `AuthPages.test.tsx` | 27 passed |
| web `App.routing.test.tsx` + `EmailPages.test.tsx` | 42 passed |
| web `i18n.test.tsx` + `AuthGate.test.tsx` | 32 passed |
| `npm run typecheck`, `npm run lint` | clean |
| ruff check + format on touched Python | clean |

Process: TDD. The new API tests were red first: KeyError on the config, 404 on the new routes. Two existing tests were adjusted:
- `test_email_reset._make_client` sets `PYCARET_REQUIRE_EMAIL_VERIFICATION=false`, because those tests sign up with SMTP on to test reset;
- the exact config dict in `test_signup` gains `email_verification_required: False`.

## Concerns / follow-ups

- **Sign-up timing.** A new account does a few more inserts and a commit than a taken address. The bcrypt cost is the same on both paths. The residual difference is a few milliseconds of database work, the same residual T25 accepted for reset.
- **Repeat sign-up keeps the old password.** A user who signs up again while unverified keeps the password from the first attempt. The notice mail points them to reset, which also verifies the address.
- **Mixed branding.** The existing reset and notification mails still say "PyCaret Studio" in their body. Only the new mails use "mlflow". A follow-up branding pass can flip the `render_html` default.
- **Before opening public sign-up in prod.** Configure SMTP in `/opt/mlflow-es/.env` (and SPF/DKIM), deploy this migration, and send a test reset to confirm delivery. Then set `PYCARET_ALLOW_PUBLIC_SIGNUP=true`: verification turns on automatically.
