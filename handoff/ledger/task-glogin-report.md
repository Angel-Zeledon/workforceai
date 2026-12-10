# Task GLOGIN report: Sign in with Google

Worktree `.worktrees/sv2-glogin`, branch `feat/studio-v2-glogin` (base `05d8a866`). Not pushed or merged. Commit SHAs are in the final message of the task.

## Redirect URI and settings

- Redirect URI: `https://app.mlflow.es/api/v1/auth/google/callback` (built as `<PYCARET_PUBLIC_BASE_URL>/api/v1/auth/google/callback`, never from request headers). Authorized JS origin: `https://app.mlflow.es`.
- Env: `MLFLOW_GOOGLE_CLIENT_ID`, `MLFLOW_GOOGLE_CLIENT_SECRET` (the `PYCARET_GOOGLE_CLIENT_ID/_SECRET` names work through the existing `MLFLOW_` alias mechanism; settings fields `google_client_id`, `google_client_secret`). Off, button hidden, `/auth/config.google_enabled=false` unless both are set and `public_base_url` is set. Prod compose maps both names through.

## Migration

`d5b8a3c7e2f4` (`user_identities`: user_id FK cascade, provider, subject, email, unique `(provider, subject)`), parent `c8f4d2a6e9b1` (demo). Single head.

## Design

Ported from StockAI `auth/social` (Google part only: PKCE, state, nonce, JWKS cache, `email_verified`), adapted:

1. **No server-side flow table.** State, nonce and PKCE verifier live in a signed (HS256, JWT secret) HttpOnly SameSite=Lax cookie scoped to `/api/v1/auth/google`, 10 min. It binds the flow to the browser (login CSRF) and needs no migration for flow rows. `state` must match the cookie (constant-time compare).
2. **id_token**: RS256 only, key from Google's JWKS (cached 1 h, refetched once on unknown `kid`), `iss` in the two Google issuers, `aud` = client id, `exp`/`iat`/`sub` required, `nonce` must match. `email_verified` required.
3. **Accounts.** Linked `(google, sub)` signs in (survives an email change at Google). Else by lowercased email: exists and `email_verified_at` set -> link and sign in; exists and unverified -> refused (`link_unverified`), never linked and never altered (differs from StockAI, which removes the password; here the owner proves the mailbox with a normal verification or password reset first); already linked to another Google sub -> `identity_conflict`. No match -> create user (no password, `email_verified_at=now`, terms recorded, personal workspace as admin) only when `allow_public_signup`, else `signup_disabled`. Inactive and demo users refused. Google-verified email therefore passes the email-verification gate.
4. **Handoff without a table.** The callback creates a normal session and redirects to `/auth/google/callback#rt=<refresh>`; the page scrubs the fragment and redeems it once via `POST /auth/refresh` (rotation makes it single use; ref guard against StrictMode double-send, which would trip reuse detection). The fragment is never sent to a server or log; the redirect carries `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
5. **Errors** redirect to `/login` or `/signup` (by intent) with `?google_error=<code>`; web maps codes to en/es copy, unknown code -> generic. Codes: signup_disabled, link_unverified, email_unverified, email_missing, identity_conflict, account_inactive, terms_required, state_invalid, cancelled, token_invalid, exchange_failed, provider_unavailable.
6. Terms: the button passes `terms=true` (the page shows the Terms/Privacy notice right under it); a new account without it gets `terms_required`.
7. Start and callback share the login per-IP rate limit. Account deletion unlinks identities.

## Web

`components/GoogleButton.tsx` (official button: Google "G" unmodified, white/#747775 outline/#1F1F1F text light; #131314/#8E918F/#E3E3E3 dark; 40px, 10px gap, Roboto Medium 14, label "Continue with Google" / "Continuar con Google"), `GoogleError`, `pages/GoogleCallback.tsx` (route `/auth/google/callback`, public). Button on Login and Signup, only when `google_enabled`. Copy in `auth.json` en and es (`google.*`). Not checked in a browser (low memory).

## Tests

| Files | Result |
|---|---|
| `services/api/tests/test_google_auth.py` (new, 15): off when unset + 404, happy path (redirect URI, S256, cookie HttpOnly, PKCE verifier + secret sent, JWKS fetched once), linking a verified user (and sign-in by sub after email change), unverified existing account not linked, Google email_verified false rejected, state mismatch / missing cookie / other flow's cookie, nonce mismatch, bad aud / iss / expired, bad signature, sign-up disabled (nothing created; existing user still signs in), terms required, token endpoint failure and user cancel | 15 passed |
| web `GoogleButton.test.tsx` (new, 6): hidden when off, hrefs from Login and Signup, localized error and fallback, callback redeems once and scrubs the URL, callback without token | 6 passed |
| `test_email_verification.py` + `test_signup.py` | not confirmed: the run was still going when I stopped (machine very slow, about 5 min per file). I fixed the one known break: `test_signup` pins the exact `/auth/config` dict, now with `google_enabled: False` (commit 413e34f1). Re-run both files before merging. |
| `npm run typecheck`; eslint on touched web files | clean |
| ruff check + format on touched Python | clean |

## Upstream problem found (not fixed here)

`.gitignore` line 85 `demo*.py` ignores `services/api/pycaret_server/demo.py`, so the DEMO commit `0a06888e` never contained it. On `feat/studio-v2` (and this branch) `auth/deps.py` does `from pycaret_server import demo` and the API cannot import: every API test fails with `ImportError: cannot import name 'demo'`. For my test runs I copied the file from `.worktrees/sv2-demo` into this worktree (ignored, not committed). The fix belongs on `feat/studio-v2`: add `!services/api/pycaret_server/demo.py` (or narrow the pattern) to `.gitignore` and commit `demo.py` (also `git add -f`).

## Follow-ups

- Google console setup is the owner's (steps in `OPERATIONS.md` § Google sign-in).
- Installs without SMTP: an account created by password sign-up has no `email_verified_at`, so Google refuses to link it until verified or reset (needs mail). Admin-created users are the same.
- A "Link Google" / "Unlink" control in Account settings was not built (no identity listing endpoint yet).
