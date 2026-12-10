# Review 2: LLM endpoints v1 after the fix round (feat/studio-v2-llmep, HEAD 86571cb2)

Independent read-only review (no tests run). Paths are relative to `services/api/pycaret_server/` unless noted. I re-read the code instead of trusting the report.

## Verdict: APPROVE (no new must-fix)

All 9 must-fix items of review 1 are really fixed. I found no new exploit that is blocking. There are 8 should-fix items. Two of them (S1, S2) I recommend doing before enabling the feature for everyone, because the cost is small and the target is a shared VPS with open sign-up.

## The 9 must-fix items, verified in code

1. Audit stores prompts: FIXED. `audit.py:77` adds `/llm/v1` to `SKIP_PATH_PREFIXES` and the check is at `audit.py:265`. `redaction.py:65-66` adds `llm-providers`. The gateway is mounted at the root (`app.py:412`), so the prefix matches. The audit middleware is still a `BaseHTTPMiddleware` in front of the SSE, so a real disconnect may skip the response `background` task. The watchdog covers that case (see S3). The disconnect test (`tests/test_llm_endpoints.py:1001`) did not run a real ASGI disconnect, as far as I can tell.
2. Stream without a cap: FIXED. `gateway.py:456-467` applies a wall-clock `asyncio.timeout(remaining)` to every `__anext__`, so keep-alives no longer extend the stream. `upstream.py:730-752` caps the total bytes (8 MB), the line length (1 MB) and the unterminated buffer. `_read_capped` still caps the non-stream path (2 MB, `upstream.py:240`).
3. DNS in the shared pool: PARTLY FIXED. `upstream.py:85-107` uses its own `CapacityLimiter(8)`, `fail_after(5s)` and `abandon_on_cancel=True`, so the default pool of 40 is safe. But see S4: anyio releases the limiter token when the call is abandoned, so the 8-thread cap does not bound the abandoned threads.
4. Demo routes: FIXED. `demo.py:163-171` blocks every provider, price and endpoint write route, and `("POST", "/llm/")` still blocks the gateway. The templates match the real routes (`manage.py:233-850` with the `/api/v1` prefix stripped by `route_restriction`).
5. Reservation and slot leaks: FIXED.
   - Shapes are validated at `gateway.py:94-122` (400 instead of `AttributeError`). `_run_plain` catches `Exception` and settles (`gateway.py:315-317`, `339-342`). An exception from `open_stream` goes through the `BaseException` handler (`gateway.py:545-556`) and settles, closes the client and releases.
   - `Settlement` swallows `finalize` errors and runs once (`gateway.py:160-197`). The release is in nested `finally` blocks and is shielded (`gateway.py:413-430`). Token counts are clamped (`core.py:353-354`, `upstream.py:268-276`).
   - A stream whose body never starts is covered by `BackgroundTask(lease.abandon)` (`gateway.py:542`) and a watchdog at the stream cap + 30 s (`gateway.py:536`). `close()` is idempotent and `Settlement.done` stops a double settlement. A cancelled shielded `finalize` does not double count, because the budget UPDATE and the usage INSERT share one transaction.
6. Global caps: FIXED. `core.py:233-239` adds `total` (64) and a per-user cap (6) to the workspace (8) and key (4) caps. The Redis slots are an all-or-none Lua script with a TTL (`core.py:383-456`), so a crashed process cannot hold a slot for more than 12 minutes. The non-stream response cap is 2 MB. See S2 for the tuning.
7. `endpoint_usage`: FIXED for memory. It aggregates with `GROUP BY` in SQL (`manage.py:713-726`). Retention is in `core.py:530-546` and is scheduled every 5 minutes (`scheduler.py:498-511`). See S1 for the percentile queries.
8. FK RESTRICT: FIXED. `models.py:60-65` and migration lines 58-76 use NO ACTION. A workspace delete cascades to providers, endpoints and usage in one statement, so Postgres checks the FK at the end of the statement. The "provider in use" check is still done by the API (`manage.py:309-330`).
9. Reflected provider text: FIXED. `upstream.py:218` and `providers.py` `is_official` pass the message only when the URL host equals the preset host of the kind. Other hosts get an empty detail. `validate_base_url` now also rejects `?` and `#`.

## Migration `a7c3e5b9d214` on Postgres

- The single head is correct. Only this file has `down_revision = "f2a6d8c4b1e9"`.
- The id columns are `String(36)`, the same as `UUIDMixin` and the `users`, `workspaces` and `api_keys` ids. The types and FKs match the models.
- The `NO ACTION` provider FKs, and `SET NULL` on `llm_usage.endpoint_id`, `user_id` and `api_key_id`, are valid. The upgrade creates the tables in dependency order.
- The downgrade drops usage, prices, endpoints and providers in the right order. The indexes go with the tables.
- Limits: `BigInteger` money, and token columns are `Integer` but clamped to 1e9, which is below 2^31.
- Not deployed yet, so the missing indexes in S5 can still be added to this same migration.

## Other things I checked and found OK

- Double settlement, task leaks and deadlocks. The timer is cancelled in `close()`. `_fire` keeps a reference to its task. `_lock` is only held for dictionary updates. Every `await` in a cleanup path sits inside `CancelScope(shield=True)`. Cancel during the thread call in `_admit` is covered by `except BaseException`.
- Stream disconnect and budget. A cancelled stream settles with the estimated input tokens and the characters sent so far (`gateway.py:405-407`).
- Price TOCTOU. `prepare` snapshots prices and the budget into the `Plan`. Reserve and settle use only the snapshot. A budgeted endpoint refuses an unpriced model (`core.py:201-211`). `delete_price` refuses to remove a price a budget depends on (`manage.py:864-891`). A budget added or removed during a call is handled (`core.py:297-311`).
- The sweeper cannot kill a live stream. The limit is `max(stream, timeout) + 300` = 900 s since the last touch of `updated_at`. Every reserve and settle touches it (Core `update()` applies `onupdate`). The longest stream plus the watchdog is 630 s.
- Month rollover. A settle from the previous period is dropped by the `period_key` guard, which loses at most one call's cost.
- SQL portability. `to_char(timezone('UTC', ts))` on Postgres and `strftime` on SQLite give the same day key. The same `day` object is used in SELECT and GROUP BY, so the bind parameters match under psycopg 3. `sum()` returns `Decimal` on Postgres and is wrapped in `int()`.
- Purge. It uses short transactions and takes only row locks, with no table lock, and runs one at a time per process (`max_instances=1`).

## Should-fix (not blocking)

- S1. `manage.py:763-775`. The p50 and p95 are computed with `ORDER BY latency_ms OFFSET k LIMIT 1` over every `ok` row of the window, so Postgres sorts the whole window twice per request. With the 90-day window a workspace can accumulate millions of rows, and any member (even a viewer) can call this GET with no limit. Fix: compute the percentiles over the last 7 days or over a subquery `LIMIT 20000`, or add a rate limit to this route.
- S2. Concurrency design in `core.py:233-239`. `total=64` and `user=6` mean 11 free accounts can hold every slot for up to 600 s with slow streams from their own provider (a legitimate hold, no bug needed). That gives a feature-wide outage (429) for every tenant. Memory is also high: 64 calls with 2 MB responses, and a parsed `json.loads` is 10-20x the raw size, so up to about 2 GB. Fix: add a per-IP or per-plan concurrency cap (free: 2 per user), and lower `total` to about 16-24 on this VPS.
- S3. Cancellation leaks remain possible in rare timings. With `BaseHTTPMiddleware` in front, a client that disconnects exactly while the headers are being sent skips both the generator `finally` and the background task. The slot and the reservation are then held until the watchdog fires (630 s). A hostile client controlling its own provider can time this. Also, a thread running `core.acquire` or `core.reserve` when the request is cancelled finishes after the `except` has gone (`gateway.py:214`, `223`): an in-memory slot can leak until restart. Fix: run `acquire` and `reserve` in a shielded call (`_shielded`) and release if the result arrives after a cancel. Making `AuditLogMiddleware` pure ASGI would also remove the BaseHTTPMiddleware cancellation behaviour.
- S4. `upstream.py:97-107`. As noted in item 3, anyio 4.13 releases the limiter token when the call is abandoned (`_backends/_asyncio.py:2480-2518`), so a black-holed DNS name leaves a live thread beyond the limit of 8 for the length of the resolver timeout. The count is bounded by the call rate times about 20 s (a few hundred threads in the worst case), not by 8. Fix: take a `threading.BoundedSemaphore` inside the thread function (so it is released only when `getaddrinfo` returns), or add a short negative cache per hostname.
- S5. Missing indexes on `llm_usage`. There is no index on `created_at` alone, so `purge_old_usage` (`core.py:536`) does a full scan every 5 minutes when there is nothing to delete. `user_id` and `api_key_id` have `SET NULL` FKs without an index, so deleting a user or key scans the whole table. Add `ix_llm_usage_created`, and `(user_id)` and `(api_key_id)`, to the migration while it is not yet in production.
- S6. Under-count on disconnect in the non-stream path. `gateway.py:333-337` settles a cancelled plain call with 0 tokens, while the provider has already billed the prompt. A member can loop "send a 1 MB prompt, disconnect" to use the key without touching the budget (the stream path already estimates). Fix: settle with `estimate_input_tokens(req)` on cancel.
- S7. Sync DB work on the event loop. `gateway.py:572` calls `db.close()` directly, which is a ROLLBACK round trip on Postgres (`manage.py:164` already uses a thread for the same call). `test_provider` (`manage.py:335-415`) is `async def` and calls `_require_admin`, `_provider` and `decrypt` directly. Use `await _thread(db.close)` and `run_in_threadpool` for these. `_read_json` also runs while the auth session still holds a pooled connection (nginx buffering hides this; keep `proxy_request_buffering` on).
- S8. Smaller items.
  - `manage.py:335-415`: the per-IP test limit uses `client_ip`. If `trust_forwarded_for` is off in production, every user shares the proxy's bucket (30 per 5 min), so one account can lock the test button for everyone. Confirm the prod setting and hop count.
  - `manage.py:143-170`: `test_provider` with `provider_id` plus a different `base_url` sends the stored key to that URL. `PATCH base_url` does the same on the next call. Both need admin, but one admin can read another admin's key this way. Require the key to be re-entered when the URL changes.
  - Writers (not admins) can delete and recreate an endpoint, which resets its `spent_micro` (`manage.py:633-641`). The budget therefore limits only honest writers. Say so in the docs, or require admin to delete.
  - `core.py:253`: a call planned before a month change can reset the counters back to the old period at the boundary (very narrow).
  - Several API processes with the scheduler each run the purge at the same time. Add `ORDER BY id` to the batch select, or an advisory lock.
