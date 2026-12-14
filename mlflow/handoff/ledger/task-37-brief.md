## Task 37: Rate limiting on public auth endpoints

**Do:** App-level, per-IP (and per-email where applicable) rate limiting on
`POST /auth/login`, `POST /auth/signup` and the password-reset endpoints
(Task 25): sliding window, limits in settings (defaults: login 10/min per IP
and 5/min per email; signup 5/hour per IP), Redis-backed when the Redis queue
backend is configured, in-memory otherwise; 429 with `Retry-After`; respects
the proxy's forwarded-for header only when a trusted-proxy setting is on.
Document in `.env.example` and the prod compose notes. Tests for each limit,
the reset after the window, and the forwarded-for trust switch. New
dependency (if any) → ADR text in the report.
**Depends on:** Task 8.

---

