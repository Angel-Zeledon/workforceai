# Review: sau (AU-1 to AU-10)

Diff: `review-sau.diff` (base 38ee22fa, commits d7cbbabd and 6da1cafa). Ran `test_security_auth_sessions.py`: 18 passed. All line references below are to the sv2-sau worktree under `services/api/pycaret_server/`.

## Findings check

- **AU-1, redaction: OK.**
  - Secret-bearing routes keep only field names. Elsewhere, scrub covers exact names, substrings and URL userinfo, and a scalar top-level body becomes `{"_value": "***REDACTED***"}`.
  - The migration uses a frozen copy of the rules, keyset-paginates by `id` in batches of 500, and rewrites a row only when `cleaned != payload`.
  - It is idempotent: the `_redacted` short-circuit and `***REDACTED***` are fixed points.
  - It is safe on Postgres: `ADD COLUMN` is nullable (metadata only), and there is no table rewrite or long lock beyond the row updates.
  - Weaknesses: per-row UPDATEs inside one transaction (Minor 1), and old scalar `_value` rows are not redacted (Minor 2).
- **AU-2, prod guard: OK.**
  - It rejects the empty string, all three shipped strings and the placeholder fragments.
  - A real random secret cannot match. Hex has no `-`, and a urlsafe-base64 collision with an 8-or-more-character fragment is about 64^-8.
  - The entrypoint generates a 0600 hex secret, and compose passes an empty value through.
  - helm and `docker-compose.prod.yml` already require the secret and ship no default.
- **AU-3, `tokens_valid_after`: partly OK.**
  - Refresh tokens are opaque DB sessions. `_revoke_sessions` revokes them on password change and reset, so refresh tokens are covered.
  - API keys are untouched, per the ruling.
  - The only two `decode_token` consumers (`auth/deps.py` and the runs WebSocket) both check the cut-off, and the WebSocket now also checks `typ`.
  - Same-second gap: real but narrow.
    - `iat >= int(cutoff)` accepts any token minted in the same wall-clock second as the cut-off, including one minted just before the change.
    - The window is at most 1 s, and it requires the attacker to hold a fresh token minted in that exact second. This is low severity.
    - Suggested fix: add `users.token_version` (int, default 0) and a `tv` claim in the access token. Bump it on change, reset and reuse. Compare for equality.
    - That removes clock and precision issues, and the kept session just refreshes into the new version.
    - A sub-second alternative would store the cut-off with microseconds and put a float `iat` or a `jti` timestamp in the token. The counter is simpler and more robust.
- **AU-4: scopes OK, binding not enforced.**
  - Production has no API keys yet, so refusing workspace-bound keys is not a breaking change in practice. New keys with `workspace_id` get 422, and legacy keys with a `workspace_id` get 401. The web UI never sends `workspace_id`.
  - Existing keys with unknown scopes become read-only. This is fail closed and acceptable.
  - Minimal correct enforcement, for later:
    - `get_current_user` puts the key's `workspace_id` on `request.state`.
    - Every workspace and project access helper (`api/workspaces.py`, `api/project_access.py`) then does two things: it denies when the resolved workspace differs from the key's, and it skips the superuser shortcut for bound keys.
    - List endpoints filter by that workspace.
  - Until then, fail closed is the right call. The 401 would be better as 403.
  - A `read` key cannot call POST-shaped read endpoints (predict and query). That is acceptable but should be documented.
- **AU-5: OK.** Unknown and password-less accounts run bcrypt against a dummy hash, and `_fail()` is identical in both branches. Residual: the first unknown-account login pays for an extra `hash_password` through the lazy `lru_cache` (Minor 3).
- **AU-7: not fully met.** See Important 1.
  - The per-(email, IP) limit is not weaponisable from another IP. `client_ip` takes the `parts[-hops]` entry from the right, so with trust on and HOPS=2 behind two proxies it is correct and not spoofable.
  - A header with too few entries falls back to the peer, which is safe.
- **AU-8: partly OK.** Rotation plus reuse detection works, and the 30 s grace covers the multi-tab race. It over-triggers, though. See Important 2.
- **AU-9: OK.** The detail string is fixed and the error is logged.
- **AU-10: OK.** The worker and `doctor` mask the URL. No other log site for `redis_url` or `database_url` was found.
- **Migration a3522c874369 (chains after 492abec9d229).**
  - Nothing order-dependent. It touches only `audit_logs` rows and adds `users.tokens_valid_after`. The redaction rules are frozen, so no later edits to `redaction.py` matter.
  - On re-chain, change only `down_revision` and run `alembic heads`.
  - `test_sau_migration_is_the_single_head_after_dismissals` walks down from the head to 492abec9d229, so it survives a re-chain either way. The name is stale.
  - If saz or another package also adds a `users` or `audit_logs` column, there is no conflict.
  - The downgrade uses `batch_alter_table`, which is fine on Postgres.
- **Tests: good coverage, with gaps.**
  - The 47 new tests are TDD, and the migration round trip is exercised.
  - Missing:
    - a weaponisation test for the global cap;
    - a logout or password-change followed by a stale refresh, the false positive;
    - a test of the same-second behaviour;
    - a migration idempotency rerun;
    - a scalar `_value` row.
  - `test_global_per_email_cap_counts_only_failures` (`tests/test_security_auth_sessions.py:258`) asserts that three failures from other IPs make the correct password return 429. That is the weaponisation, and it is encoded as expected behaviour.

## Issues

### Critical
None.

### Important

1. **The global per-email failure cap re-creates third-party lockout (AU-7).**
   - `api/auth.py:224` (`check_limit` runs before the password check) and `config.py:~216` (default 100 failures per 900 s).
   - One attacker IP, limited only by `login:ip` at 10 per minute, reaches 100 failures in about 10 minutes. The victim then gets 429 even with the right password, and the attacker needs only about 7 attempts per minute to keep it up. The test at `tests/test_security_auth_sessions.py:258` demonstrates this.
   - Fix options, any one:
     - Exempt the (email, IP) pairs that have a prior successful login, using a small recent-success set.
     - Make the global cap a soft control: a progressive delay, or a captcha or step-up for unknown IPs, rather than a hard 429 before verification.
     - Apply the cap only to IPs with no prior success for that account.
   - Alternatively raise the cap substantially and document the residual risk, but the first two options remove it.
2. **Refresh reuse detection fires on any revoked session, not only rotated ones (AU-8).**
   - `api/auth.py:303` and `api/auth.py:269-282`.
   - `revoked_at` is also set by logout (`api/auth.py:341`), by `_revoke_sessions` on password change and reset (`api/auth.py:381`) and by API-key revocation. A stale tab or old device presenting its refresh token more than 30 s after any of those revokes every session of the user.
   - Example: change the password on device A, then device B's stale token triggers a full logout of A. This is a self-DoS and a poor user experience.
   - Fix: record the cause, for example `rotated_at` or `replaced_by_id` on rotation only, and run reuse detection only for rotated rows. Alternatively treat only rows with `replaced_by` set as reuse.
   - Optionally scope the revocation to the token family, not all sessions.
   - Add tests for logout then stale refresh, and password-change then stale refresh.

### Minor

1. `migrations/versions/20261113_1400_a3522c874369...py:~108`: one UPDATE per changed row inside a single transaction. This is fine at current volumes. Batch with `executemany`, or commit per chunk, if `audit_logs` grows large.
2. The same migration, around line 108: legacy rows with a scalar top-level body stored as `{"_value": <raw>}` are not redacted. The middleware now writes `REDACTED`, but the migration leaves old values. Add `_value` handling for non-secret routes.
3. `api/auth.py:~253`: `_dummy_password_hash` is computed lazily, so the first unknown-account login takes about twice as long. Compute it at import time or in lifespan.
4. `auth/deps.py:~97`: workspace-bound keys return 401. Prefer 403 with a clear message so clients do not treat it as an expired credential.
5. `auth/deps.py:~46` (`token_is_current`): the same-second gap described above. Replace it with a `token_version` counter.
6. Test name `test_sau_migration_is_the_single_head_after_dismissals` is stale after a re-chain. Rename it.

## Assessment

**Needs fixes.**

Must-fix:
1. AU-7: the global per-email failure cap must not let a single third-party IP lock out a chosen account. Exempt known-good IPs for that account or soften the cap, and fix the test that currently asserts the lockout.
2. AU-8: limit reuse detection to rotated sessions only. Do not trigger it on logout, password change or reset revocations, and add tests.

Optional: AU-3 token-version counter; migration `_value` handling. Everything else is approved.
