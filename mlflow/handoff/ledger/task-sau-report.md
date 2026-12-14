# Task sau report: authentication, audit log, secrets hygiene (AU-1 to AU-10)

- Worktree `.worktrees/sv2-sau`, branch `feat/studio-v2-sau`, base `38ee22fa`. Not pushed or merged.
- Commits:
  - `d7cbbabd`: AU-1 and AU-2.
  - `6da1cafa`: AU-3 to AU-10, UI copy and release notes.
- Migration `a3522c874369` comes after `492abec9d229`. It is the single head and it round-trips. It does two things:
  - it redacts existing `audit_logs` rows, one-way;
  - it adds the nullable column `users.tokens_valid_after`.
- I did not touch `runs/orchestrator.py`.

## Findings

| ID | Status | What changed |
|---|---|---|
| AU-1 High | Fixed | New module `pycaret_server/redaction.py`. For secret-bearing routes (`/secrets`, `/webhooks`, `/connections`, `/llm/settings`, `/auth/api-keys`), the audit log keeps only the request's field names. On all other routes, fields are redacted by exact name (`value`, `secret`, `headers`, …) and by substring (`*password*`, `*token*`, `*secret*`, `*credential*`, `*api_key*`, `*authorization*`, …), and credentials inside URLs are masked. The migration applies a frozen copy of these rules to existing rows. |
| AU-2 High | Fixed | `compose.yml` no longer sets a default JWT secret. The entrypoint generates one and saves it to `/data/.secrets/jwt.secret` (mode 0600). Public sign-up now defaults to false in both compose and `.env.example`. The prod guard rejects every shipped secret value and any placeholder-shaped string (`dev-only`, `change-me`, `replace-me`, `do-not-use`, …). Outside prod, `warn_on_weak_secrets` logs a warning at every boot. |
| AU-3 Med | Fixed, per ruling | Password change and password reset set `tokens_valid_after`. `get_current_user` and the run-events WebSocket then reject any access token with an earlier `iat`. The WebSocket now also checks the `typ` claim. The caller's kept session refreshes normally. API keys are not revoked. The en and es copy on the password-change form and the reset-done page now says that API keys keep working. |
| AU-4 Med | Fixed | The scope vocabulary is `read` and `write`. A key without `write` can only make GET, HEAD and OPTIONS requests. A key with no scopes keeps full rights. Creating a key with an unknown scope or a `workspace_id` returns 422. Old keys that carry a `workspace_id` now get 401 (fail closed). Old keys with unknown scopes become read-only. |
| AU-5 Low | Fixed | When the account does not exist, login still runs bcrypt against a dummy hash, so timing no longer reveals whether the account exists. |
| AU-7 Low | Fixed (T37 limiter extended) | The tight per-email limit is now keyed on email plus client IP. A looser global cap counts only failed logins per email: `rate_limit_login_email_global` (default 100), with `rate_limit_login_email_global_window_seconds` (default 900). It is built on new `check_limit` and `record_hit` functions (Lua for Redis, plus the in-memory store). |
| AU-8 Low | Fixed | If a rotated refresh token is presented again more than `refresh_reuse_grace_seconds` (default 30) after rotation, every session is revoked and access tokens are cut off. Within the grace window it gets a plain 401, which tolerates the multi-tab refresh race in `state/auth.ts`. |
| AU-9 Low | Fixed | `/readyz` returns a fixed detail string and logs the underlying error. |
| AU-10 Low | Fixed | The worker masks the Redis URL in its logs. `pycaret-server doctor` also masks the Redis and database URLs. |
| AU-6 Low | Documented only (ruling) | Added a comment at the sign-up 409 and a `DOCS` line in the release notes. |

## Tests

Tests are TDD. Before each fix I confirmed the matching new tests failed: 17 on the AU-1 path, 9 for AU-1 migration/AU-2, and 14 for AU-3 to AU-10.

New test files:
- `services/api/tests/test_security_audit_secrets.py`: 29 tests, green.
- `services/api/tests/test_security_auth_sessions.py`: 18 tests, green.

Regression runs, two files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`:

| Files | Result |
|---|---|
| `test_account.py` + `test_email_reset.py` | 49 passed |
| `test_session19.py` + `test_session20.py` | 23 passed |
| `test_session21.py` + `test_signup.py` | 28 passed |
| `test_config_prod.py` + `test_external_deployments.py` | 38 passed |
| `test_billing.py` + `test_security_audit_secrets.py` | 67 passed |
| `test_security_auth_sessions.py` + `test_ratelimit.py` | 33 passed |
| `test_api.py` + `test_ratelimit.py` | 36 passed |

`test_ensembles_api.py` was not re-run. Its only overlap with this package is the audit log.

Ruff check and ruff format are clean on the changed files. I did not run the web vitest suite because this worktree has no `node_modules`. The web change is copy only (four JSON values), and all four files parse.

## Open items

1. **Workspace binding for API keys is not enforced.** It is refused instead. Enforcing it needs a check in each role helper, plus the superuser shortcuts in `api/workspaces.py` and `api/project_access.py`. Those files are saz's area (AZ-1), so this is left for after the merge.
2. **AU-7 behind an untrusted proxy.** If `PYCARET_TRUST_FORWARDED_FOR` is off behind a proxy, every client shares one IP. The (email, IP) limit then behaves like the old per-email limit. The prod guide should tell operators to turn trust on behind their proxy.
3. **Old tokens in the same second.** The `iat` claim has one-second resolution, so a token issued in the same second as a password change is still accepted.
4. **Merge overlap.** `api/auth.py`, `auth/deps.py`, `config.py` and `audit.py` may also be edited by other packages. The migration chains after `492abec9d229`. If another package also adds a migration after that head, one of the two must be re-parented when merging.

## Fix round 1 (review `task-sau-review.md`, FIX_BASE 6da1cafa)

Commits:
- `1b912a04`: merges `feat/studio-v2`. The release-notes conflicts are resolved by keeping both sides.
- `8848a626`: the fix round.

Migration `a3522c874369` is renamed to `20261115_1100_…_sau_audit_redaction_token_version.py` and now chains after `c4e7a2d9b1f3`. `alembic heads` shows one head: `a3522c874369`.

- **AU-7 (Important 1).** The hard global cap per email is gone. Login now has four rules:
  1. A limit per IP across all emails (T37).
  2. A limit on every attempt per (email, IP).
  3. A throttle on failed attempts per (email, IP): `rate_limit_login_email_ip_failures`, default 20 per 900 s.
  4. A soft per-email backoff. Once an email reaches `rate_limit_login_email_global` failures (default 100) from all IPs, only IPs that have themselves failed for that email get 429. A correct password from an IP that has not been failing is never blocked.

  The new `peek_limit` helper in the T37 limiter reads a count without recording anything. The round-0 test asserted the lockout, which was the bug. It is replaced by `test_soft_global_backoff_never_blocks_a_clean_ip` and `test_failure_throttle_is_per_email_and_ip`.
- **AU-8 (Important 2).** Rotation sets a new column, `sessions.rotated_at`. Reuse detection now fires only on rotated rows. A token revoked by logout, password change or reset gets a plain 401 and nothing else is revoked. New tests: `test_stale_token_after_logout_is_a_plain_401` and `test_stale_token_after_password_change_is_a_plain_401`.
- **AU-3 (optional).** `users.tokens_valid_after` is replaced by `users.token_version` (int, default 0) and a `tv` claim in the token. Validation is an equality check. Password change, reset and refresh reuse all bump the version. Tokens minted before the upgrade have no `tv` and count as 0. New tests: `test_token_minted_in_the_same_second_is_still_cut_off` and `test_token_without_version_claim_matches_version_zero`.
- **Minors fixed:**
  - The migration also redacts legacy scalar `{"_value": …}` rows, and a rerun is idempotent (tested).
  - The dummy bcrypt hash is now computed at startup.
  - Workspace-bound keys get 403 instead of 401.
  - The migration test is renamed `test_sau_migration_is_on_the_single_head_chain` and asserts `down_revision == "c4e7a2d9b1f3"`.
  - The release notes now document that a `read` key cannot call POST-shaped reads such as predict.
- **Not done (Minor 1):** the migration still runs per-row UPDATEs. That is fine at current volumes.

Tests, two files at a time, all green:

| Files | Passed |
|---|---|
| `test_security_auth_sessions.py` + `test_security_audit_secrets.py` | 52 |
| `test_migration_text_revisions.py` + `test_recommendation_dismissals.py` | 14 |
| `test_account.py` + `test_email_reset.py` | 51 |
| `test_api.py` + `test_ratelimit.py` | 36 |
| `test_signup.py` + `test_config_prod.py` | 34 |
| `test_session20.py` + `test_session21.py` | 26 |

I did not run the new tests against the round-0 code first. They assert the reverse of the round-0 behaviour the review flagged: the old test asserted the lockout, and the reviewer confirmed the false positives and the same-second gap by reading the code.

Ruff is clean on all changed files. The F811 and I001 warnings left in `test_drift_alert_idempotent_open.py` come in with the merge from upstream and were not introduced here.
