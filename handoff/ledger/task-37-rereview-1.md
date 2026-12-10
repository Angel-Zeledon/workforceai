# Task 37 re-review, fix round 1 (2815292f..581db056)

Verdict: **Approved**. No open Critical or Important items.

Checks run: `uv run --package pycaret-server pytest services/api/tests/test_ratelimit.py -q` -> 15 passed (only the existing alembic deprecation warnings).

## Controller asks, verified
1. Bounded in-memory store: DONE. `_sweep` every 256 hits drops keys whose newest hit has left that key's own stored window. Hard cap `max_keys=10_000` evicts least-recently-touched first. Tests: `test_memory_keys_evicted_after_window`, `test_memory_key_cap_holds`.
2. X-Forwarded-For: DONE. A header shorter than the hop count, or a selected token that is not a valid IP, falls back to the socket peer. IPv6 is collapsed to /64 and IPv4-mapped addresses are unwrapped. Tests cover short header, garbage token, `<script>`, trust off, hops=2, and a client-prepended spoof at hops=2.
3. Redis tests: DONE. `FakeRedis` (stub) covers allow, deny, bytes score decoding, Retry-After, a hashed key (no email in the key name), and memory untouched while Redis is healthy. `BrokenRedis` covers the fallback branch. A bad redis URL is also tested.
4. Redis error fallback: DONE. Socket timeout is now 0.5 s. On error the limiter uses memory for a 30 s cooldown, with one warning per outage and an info line on recovery.
5. Minors: DONE.
   - Monotonic clock for memory.
   - Hashed Redis keys.
   - Field validation (`ge`/`ge=1`).
   - IPv6 /64 collapse.
   - Construction errors handled.
   - Docs note on the shared proxy bucket and email lockout.
   - Not done, acceptable: `redis.call('TIME')`, EVALSHA.

## Regression analysis
- Eviction abuse (Low, accepted). To push a victim's or the attacker's own key out of the LRU, an attacker must create about 10k distinct live keys. The per-IP limit (10 per minute) plus the /64 collapse means that needs roughly 1000 distinct IPs per minute, which is a botnet scale. At that scale the attacker already has per-IP headroom. Impact is limited to one reset of the targeted counters, in exchange for a hard memory bound, which is the right trade. Blocked hits still re-insert the key as most recent, so a key under active attack stays young and is evicted last. This only affects the fallback or in-memory deployment. With Redis healthy there is no cap.
- Eviction order is correct. The dict is insertion-ordered, `pop` and re-insert on each touch gives LRU, and `next(iter())` drops the oldest.
- Sweep thread safety: it runs inside `self._lock`, together with the mutation. O(n) over at most 10k keys every 256 hits is negligible.
- Fallback does not double-count. Each call goes to exactly one store. A failed `eval` is not retried in Redis, and memory is hit once. Theoretical edge: a Redis timeout after the script ran could count one hit twice (once in Redis, once in memory). That is negligible.

## Minor, no action required
- `_redis_down_until` and `_outage_logged` are updated without the lock. Races are benign: at worst one duplicate warning or one extra Redis retry.
- Counters reset when the store flips between Redis and memory, so an attacker who can trigger Redis errors gets a fresh budget on each flip. This is inherent to a degraded mode.
- Redis score time is still `time.time` (replica skew), as before.
