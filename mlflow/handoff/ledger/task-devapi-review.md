# Review: feat/studio-v2-devapi (0eb7ea3d, ab79acd0; base 83a68a55)

Checks run: `tests/test_public_api.py` = 485 passed (94 s, worktree .venv). I did not run the auth file separately (test_public_api already exercises the auth path); no warnings beyond alembic deprecation. Merge dry-run with feat/studio-v2-everify via `git merge-tree`.

### Spec Compliance
- Spec compliant on scope table, admin/key-minting rules, X-API-Key, public docs, rate headers, idempotency, app name. Idempotency has robustness gaps (below).
- Cannot verify: nginx proxying of /api/docs on prod (design claim only).

### Strengths
- Scope derivation is by method + prefix + `require_admin` dependency walk, plus an override table: no per-router opt-in, so new routes are covered automatically. Scope is checked before rate limit (403s do not burn budget).
- Fails closed for predict-only and admin keys on any unlisted route (an unlisted GET needs `read`, other methods need `write`, `/admin/*` or `require_admin` needs `admin`). Unscoped keys no longer reach `/admin`.
- Superuser bypass dropped via `set_committed_value` (never dirty; session has `expire_on_commit=False`, so it holds after commits).
- `POST /auth/api-keys` is session-only, `admin` mintable only by a superuser (checked at session level, so a key cannot mint at all). Scope list validated against a closed vocabulary.
- Idempotency: key hash includes user id + route (experiment/deployment id) + key; access checks run before `begin`; atomic `SET NX` claim; fingerprint mismatch gives 422, in-flight gives 409; release on any exception.
- Rate limit keyed on `apikey:<key.id>` (hashed again for Redis), bounded memory store (max_keys 10k), Redis failure degrades to memory. Pure-ASGI header middleware.
- Websocket `/runs/{id}/events/ws` is JWT-only (`?token=`), so keys cannot reach it: fails closed. SSE and FileResponse downloads go through `CurrentUser`, so scope-checked.
- OpenAPI adds only metadata/examples; no settings or secrets; admin routes are listed (names only, documented as admin scope).

### Issues
#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. Merge friction with everify (CONFLICT, needs hand resolution): `auth/deps.py` and `mailer.py` (mailer is trivial: take everify `_from_header`/`brand` and keep the "mlflow" default sender). In deps.py everify renames the old function to `get_current_user_allow_unverified` and adds a thin `get_current_user` gate on top. Resolution: put the devapi body (api_key / legacy `Security` params, `apply_api_key_policy`) into `get_current_user_allow_unverified`, delete `_enforce_key_scopes`/`_SAFE_METHODS`, keep the everify wrapper. Two follow-ups after merge:
   - `tests/test_public_api.py::_authenticated_routes` (`uses_auth` matches only `d.call is get_current_user`) will not see routes that depend solely on `CurrentUserAllowUnverified`; extend it to match both callables so the all-routes scope tests still cover them.
   - Unverified user + valid key: the key policy (and a rate-limit slot) runs before the verification gate, which is fine, but confirm the 403 `email_unverified` still wins over a scope 403 only if that is intended.
2. Idempotency stuck-pending: `claim` stores `__pending__` for the full 24 h TTL; if the process dies/restarts between `begin` and `complete` (or in-memory store is used, which is lost on restart, but Redis persists), every retry gets 409 until TTL. Give the pending marker a short TTL (e.g. 60-120 s) and extend to the full TTL on `complete`.
3. Idempotency memory store grows unbounded: `_MemoryStore` expires rows only when the same key is read. A client can create ~600 distinct keys/min (rate limit) for 24 h, which is about 860k rows per API key, never swept. Add a periodic sweep or cap (as `RateLimiter` does).
4. Mixed Redis/memory degradation: `claim` falls to memory on a Redis error but `complete`/`delete` may then hit recovered Redis (or the reverse), leaving a pending row in one store and the result in the other, which yields 409 or a duplicate. Also the memory store is per process, so with more than one worker and `runs_backend != redis` idempotency silently does not hold across workers. At least document it (the docs README claims 24 h replay unconditionally).
5. Batch fingerprint is `[filename, ignore_extra_columns]` only: the same key with a different file of the same name silently replays the first job (documented in the docstring, but not in the public README/OpenAPI text). Hash the upload content (or at least size + sha256 of the first chunk), or state it in the public docs.
6. Superuser-drop fragility: `is_superuser` is cleared only on the in-session ORM object. Any later `db.rollback()`, `db.refresh(user)` or `db.expire(user)` within the request (e.g. IntegrityError handlers) reloads True and silently restores the bypass for that key. Safer: have `_resolve_api_key` return a detached/proxy flag, or add one regression test that a route which rolls back mid-request still denies cross-workspace access for a non-admin superuser key.

#### Minor
- Session-only list is a denylist: `GET /auth/me/export` (full personal data export) and `DELETE /auth/api-keys/{id}` (a write key can revoke the owner's other keys) are reachable with keys. Consider SESSION_ONLY for the export; revoking is acceptable but note it.
- `deployments.py:_key_workspace_mismatch` reads only `x-pycaret-key`; an `X-API-Key` caller bypasses the (currently dormant, bound keys refused) workspace-binding check. Read both headers now so it does not become a hole when binding ships.
- Replay when the stored resource was deleted (`db.get` returns None) falls through to creating a new resource but the claim row still points at the deleted id; subsequent retries create again. Edge case.
- No tests for: batch idempotency, cross-user same-key isolation, concurrent 409, TTL expiry, memory growth, unlisted-route-denied (the table test is derived from the same function it asserts against, so a "new unlisted route is denied for predict/admin key" test is missing; trivially true by design, add a 5-line test with a temp route).
- Rate limit is per process in memory without Redis (documented in module docstring, not in public README).
- OpenAPI lists `/admin/*` and `/setup/*` paths publicly; no secrets, but consider hiding `setup` from the public schema.
- Method sensitivity verified: same path GET read vs POST write handled by (method, template) key; the override table is method-aware. `POST .../validate` and `.../wait` as `read` is intentional; `POST connections/*/test|preview` stay `write` (fail closed).

### Verdict
Approve after the everify merge resolution is planned (item 1) and idempotency pending-TTL/memory-growth (items 2-3) are fixed; items 4-6 are should-fix hardening.

---

## Re-review 1 (0eb7ea3d..4c7041e6; merge dd2a7e95 excluded)

Tests: `test_public_api.py` + `test_email_verification.py` = 525 passed (17 min). 42 warnings, the alembic deprecation seen before plus others I did not itemise.

### Verdict
Approved. All six must-fix/should-fix items verified fixed in code; no new Critical or Important findings.

### Verified
- Both dependencies enforce scopes: policy lives in `get_current_user_allow_unverified`, `get_current_user` wraps it with `_require_verified`; `_enforce_key_scopes` is gone. Route-table test now covers both dependencies (asserts `/auth/me` listed).
- Unverified-user keys: `_require_verified(user)` runs before `apply_api_key_policy` on the key path, so it uses no rate budget and also blocks allow-unverified routes. The WebSocket handler also got the same gate (runs.py, 4403). Test present.
- Pending TTL: pending marker 120 s (`idempotency_pending_ttl_seconds`), `touch()` after the batch upload is staged, 24 h only on `complete`. Test with injected clock confirms crash lapse and 24 h replay.
- Memory store: `MemoryStore` sweeps every 512 writes and caps at 50k rows, oldest evicted. Test present.
- Redis: no fallback; `StoreUnavailable` becomes 503 + `Retry-After: 5`. Claim retries 3 times for the SET-NX/GET expiry gap. Test present.
- Batch: fingerprint = name + SHA-256 of contents + options, hashed after access checks, streamed in 1 MB chunks with the staging size cap (413), file rewound. Reclaim when the replay target was deleted.
- Superuser drop: WeakSet + SQLAlchemy `refresh` listener re-applies it after `rollback`/`refresh`/`expire`; test asserts it is not persisted.
- `_key_workspace_mismatch` reads `X-API-Key` then `X-PyCaret-Key`; `/auth/me/export` is SESSION_ONLY. Tests are meaningful (8-thread race with exactly one winner, per-user isolation, redis 503, unverified key).

### Remaining (Minor)
- `Idempotency._put` swallows `StoreUnavailable` on `complete`: if Redis fails after the resource was created, the marker lapses in 120 s and a retry would duplicate. Rare; log is the only trace. Consider surfacing in the response headers or accepting and documenting.
- Without Redis the idempotency store (and the API-key limiter) are per process; documented, relies on a single worker.
- `DELETE /auth/api-keys/{id}` by a write key still allowed (noted before, accepted).
- `scopes.py` now imports `pycaret_server.db.User` at module load; fine today (tests pass), watch for circular imports if `db` ever imports auth.
