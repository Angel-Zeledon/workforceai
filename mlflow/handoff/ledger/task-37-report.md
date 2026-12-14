# Task 37 report: rate limiting on public auth endpoints

Branch feat/studio-v2-t37 (base 2072988c). Status: DONE_WITH_CONCERNS.

## What changed
- services/api/pycaret_server/ratelimit.py (new): `RateLimiter` (sliding-window log; in-memory deque, or Redis sorted set via an atomic Lua script when `PYCARET_RUNS_BACKEND=redis`, using `redis_url`; fails open on Redis errors, logged). Injectable `clock`. Helpers `limit_by_ip(scope, limit_setting, window_setting)` (FastAPI dependency), `enforce_limit(request, scope, subject, limit, window)`, `normalize_email`, `client_ip`. 429 body is generic, with `Retry-After`. Rejected hits are not recorded.
- Limiter lives on `app.state.rate_limiter`, created lazily per app, so every TestClient/app gets fresh counters.
- api/auth.py: login = per-IP dependency + per-email check (lowercase/strip, same 429 whether or not the account exists, counted before the DB lookup); signup = per-IP dependency.
- config.py: `rate_limit_enabled`, `rate_limit_login_ip=10`, `rate_limit_login_email=5`, `rate_limit_login_window_seconds=60`, `rate_limit_signup_ip=5`, `rate_limit_signup_window_seconds=3600`, `trust_forwarded_for=False`, `forwarded_for_hops=1` (all `PYCARET_`-prefixed). A limit of 0 disables it.
- .env.example documents all settings; infra/docker/docker-compose.prod.yml sets `PYCARET_TRUST_FORWARDED_FOR=true`, `PYCARET_FORWARDED_FOR_HOPS=2` (caddy and nginx both append to X-Forwarded-For; api not published).
- tests/test_ratelimit.py: 7 tests (email limit + case-normalisation + identical 429, IP login limit, signup limit, window reset via fake clock, XFF ignored by default, XFF trusted with rightmost-hop, limiter unit).

## Tests
- test_ratelimit.py: 7 passed. test_signup.py + test_account.py + test_api.py: 55 passed (no test_auth*.py exists in the repo; these are the files exercising auth/login/signup). ruff check + format clean on changed .py files.
- Not run: other files calling /auth/login (test_session2x, test_deploy_kits, etc.). Each app has fresh counters, but a single test logging in >10 times from one app would now get 429.

## Task 25 (password reset) usage
Add settings `rate_limit_reset_ip` (suggest 5), `rate_limit_reset_email` (3), `rate_limit_reset_window_seconds` (3600). On the request route: `dependencies=[Depends(limit_by_ip("reset", "rate_limit_reset_ip", "rate_limit_reset_window_seconds"))]` plus `enforce_limit(request, "reset:email", normalize_email(email), settings.rate_limit_reset_email, settings.rate_limit_reset_window_seconds)` in the handler. Confirm route: per-IP only (scope "reset-confirm"). Also in the ratelimit.py docstring.

## Decisions
- No new dependency (redis client already an optional extra, late-imported). No ADR needed.
- Fail open if Redis is down (avoid locking everyone out of sign-in).
- Forwarded-for: off by default; when on, client IP = entry `forwarded_for_hops` from the right (spoof-resistant), not the leftmost.

## Release-notes text (for the controller)
- ADDED: Sliding-window rate limiting on `POST /auth/login` (10/min per IP, 5/min per email) and `POST /auth/signup` (5/hour per IP); 429 with `Retry-After`; Redis-backed when the Redis queue backend is configured, in-memory otherwise; `X-Forwarded-For` honoured only with `PYCARET_TRUST_FORWARDED_FOR`. Settings documented in `.env.example`; prod compose trusts the two-proxy chain.
- TESTS: tests/test_ratelimit.py.

## Concerns
- In-memory limiter is per process: with multiple uvicorn workers/replicas without Redis the effective limit multiplies.
- Redis path is untested against a live Redis (no Redis available); Lua script reviewed only.
- Other test files that log in many times were not run (low memory); full-suite run by controller advised.

## Fix round 1
Fixed (ratelimit.py, config.py, .env.example, tests):
1. In-memory store bounded: sweep of expired keys every 256 hits, hard cap `max_keys=10000` (least recently touched evicted). Tests: keys vanish after the window; cap holds.
2. `client_ip`: header shorter than hops, or selected token not a valid IP (`ipaddress`), falls back to the socket peer. IPv6 collapsed to /64 (Minor 7); IPv4-mapped unwrapped. Tests: short header, garbage token, client-prepended spoof with hops=2, IPv6.
3. Redis tests with a `FakeRedis` stub mirroring the Lua semantics (fakeredis not installed): allow/deny, bytes score -> Retry-After, key shape (1 key, hashed), memory untouched while healthy; broken client; bad redis URL.
4. Redis error -> in-memory fallback for a 30 s cooldown (no per-request retry/timeouts), one warning per outage with traceback, recovery logged; Redis socket/connect timeouts 0.5 s; construction errors (bad URL, missing package) also fall back (Minor 5).
5. Minor fixed: 5 (above), 6 partly (in-memory uses `time.monotonic`), 7, 8 (Redis keys are sha256 of the subject), 9 (note in .env.example about the shared proxy bucket and per-email lockout), 10 (`Field(ge=...)` on limits/windows/hops).
   Skipped: 6 remainder (Redis `TIME` and `register_script`/EVALSHA): small gain, needs a live Redis to validate; 9 Helm note: infra/helm is a README stub with no values file.
Tests: test_ratelimit.py 15 passed; with test_signup.py + test_account.py 51 passed; ruff clean.
