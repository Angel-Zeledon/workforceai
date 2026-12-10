# Task 37 review: rate limiting on public auth endpoints

Range 2072988c..2815292f (one commit). Diff read once in full. Checks run: `test_ratelimit.py` (7 passed; the only warnings are the existing alembic deprecation). Read `infra/docker/Caddyfile`, `nginx.ui.conf`, `docker-compose.prod.yml`, `cli.py`, `Dockerfile.api` and the tests that call `/auth/login`, each to evaluate one named risk.

### Spec Compliance
- ✅ Spec compliant.
  - Sliding window, per-IP plus per-email, settings with the requested defaults (login 10/min per IP and 5/min per email; signup 5/hour per IP), and a 0 value that disables a limit.
  - Redis when `runs_backend == "redis"`, otherwise in-memory.
  - 429 with `Retry-After`.
  - Forwarded-for is honoured only behind a trust setting.
  - `.env.example` and the prod compose are documented.
  - Tests cover each limit, the window reset, and the forwarded-for switch.
  - No new dependency, so no ADR is needed. The `redis` extra already exists.
- Password-reset routes are absent from this base. That is expected, and the usage recipe is in the `ratelimit.py` docstring and the report.
- ⚠️ Cannot verify from the diff: the Redis path on a live Redis (the report admits it is untested). I reviewed the Lua by reading it, and it looks correct (see "Verified" below).

### Strengths
- The email limit runs before the DB lookup and the 429 body is generic, so there is no account-existence oracle. Unknown and known emails behave identically, and a test asserts the identical body.
- Counting is symmetric: every login attempt, successful or not, counts. That matches the brief, which does not say failures only.
- Rejected hits are not recorded, so a blocked client recovers when its oldest hit leaves the window.
- The Lua script is atomic. Prune, count and add happen in a single EVAL, so there is no check-then-record race. Members are uuid-unique, so same-timestamp hits don't collapse. The key TTL is `window + 1`.
- The prune boundary is the same in both stores (`<= now - window`). The Retry-After arithmetic is correct: `ceil(oldest + window - now)`, at least 1, and exactly the instant the oldest hit leaves. The window-reset test exercises the boundary.
- The in-memory path is lock-protected. Limiter state is per app (`app.state`), so test apps are isolated. I grepped the other suites that log in: each app does one to three logins, so none comes near the limits.
- Forwarded-for uses the Nth entry from the right, so a client that prepends values cannot change the result. A test covers the spoof.
- The prod topology is correct. Caddy appends or sets the client address, nginx `$proxy_add_x_forwarded_for` appends Caddy's address, and the api sees `client, caddy`. 2 hops from the right gives the client. A client-prepended `evil,` does not change that. The api is not published, and the auth paths all go through the `/api/` location, which sets XFF. The default is off, which is the right secure default.
- `limit_by_ip` is a reusable dependency, and the Task 25 recipe is concrete.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **ratelimit.py:335, 366-373: the in-memory store never evicts keys, so it grows without bound.** A key is pruned only when that same key is hit again. Every IP and every distinct email ever seen stays in `_hits` forever, with a non-empty deque. Each IP can add 10 new email keys a minute, because the per-IP limit caps the rate but not the total. A botnet or an IPv6 /64 makes this unbounded, and a slow leak occurs even with legitimate traffic. Fix: store `(deque, expiry)` per key, or sweep opportunistically. For example, every N hits or every 60 seconds, delete keys whose newest timestamp is `<= now - window`. Also drop the key when its deque empties, and optionally cap the dict size.
2. **ratelimit.py:398-402: with a short X-Forwarded-For header, the fallback returns `parts[0]`, which the client controls.**
   - Cases: `len(parts) < hops` (for example hops=2 with one entry), or any request that reaches the api without the full proxy chain. The extracted token is also not validated as an IP, so arbitrary strings of arbitrary length become keys.
   - Impact: with trust enabled, a sender can pick its own bucket, which bypasses the per-IP limit and feeds the Important 1 growth. It is not reachable through the intended prod topology, but this is defence-in-depth on a security control.
   - Fix: if the header has fewer than `hops` entries, or the selected token fails `ipaddress.ip_address()`, use the socket peer instead (fail closed to the proxy's shared bucket) and log once.
3. **test_ratelimit.py: the Redis branch (`ratelimit.py:353-365`) and the hops configuration have no test.**
   - Gaps: the Lua call, bytes decoding, `Retry-After` from Redis and the fail-open path are all unexercised. Hops=2, which is what prod uses, is also untested, as is the short-header case.
   - Fix: add unit tests with an injected `redis_client` stub or fakeredis (which needs lupa). Cover allow/deny and the Retry-After computation from a bytes score. Cover a client whose `eval` raises, returning 0. Cover XFF with hops=2, with a short header, and with a non-IP token. Gate any live-Redis test on an env var.

#### Minor (Nice to Have)
4. **ratelimit.py:358-360, fail-open on Redis errors.** Fail-open is acceptable for sign-in availability, and it is logged. Two things make it worth improving.
   - A Redis outage silently turns brute-force protection off.
   - Each login pays up to 2 s of connect or socket timeout, twice (IP and email), with a full traceback logged each time.
   - Fix: on error, fall back to the in-memory store for that call, which degrades to per-process limiting rather than none. Add a short circuit-breaker or cool-down to avoid repeated timeouts. Log without `exc_info` after the first occurrence.
5. **ratelimit.py:376-384, 338-343: Redis construction errors are not handled.** A malformed `redis_url` or a missing `redis` package raises on the first login, which returns a 500 for all logins. Wrap this in the same fail-open or fallback handling.
6. **ratelimit.py:330, 352: the limiter uses `time.time` for in-memory limiting and for Redis scores.**
   - Wall-clock jumps distort in-memory windows. Use `time.monotonic` for the in-memory store.
   - For Redis, replica clock skew shifts the windows. Take the time from the script (`redis.call('TIME')`).
   - Use `register_script` / EVALSHA instead of sending the script body on every call.
7. **ratelimit.py:392-402: IPv6 is keyed on the full address.** One /64 gives an attacker effectively unlimited addresses. Collapse IPv6 addresses to /64 for the key.
8. **Redis keys contain the raw email (`pycaret:rl:login:email:<email>`).** This puts personal data into Redis key names and monitoring output. Hash the subject (sha256) for the key.
9. **Defaults off behind a proxy for non-prod stacks.** `infra/helm/pycaret` and any non-prod deployment behind an ingress get no trust setting, so all users share the proxy's IP. That means 10 logins a minute and 5 signups an hour for the whole instance. This is documented in `.env.example`, but add the same note to the Helm values or README. Note also that on a lockout the per-email limit lets anyone deny a victim's logins by spamming that email (inherent to per-email limits; mention it in the docs).
10. **config.py:229-240: settings are not validated.** Negative values or a zero window are silently accepted. Add `ge=0` / `ge=1` constraints (`Field`) on the limits, windows and hops.

### Assessment
**Task quality:** Needs fixes

**Reasoning:** The sliding-window logic, atomic Lua, Retry-After, email-oracle handling, rightmost-hop selection and the prod 2-hop setting are correct, and the tests that exist pass. However, the in-memory store leaks memory without bound, the XFF fallback is attacker-controlled when the header is short, and the Redis and hops=2 paths ship untested. All three are cheap to fix and should be fixed before merge.
