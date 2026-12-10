# Review: LLM endpoints v1 (feat/studio-v2-llmep vs feat/studio-v2)

Read-only review of `git diff feat/studio-v2...feat/studio-v2-llmep -- services infra`, plus a skim of the playground code in apps/web. No tests were run. Paths are relative to `services/api/pycaret_server/` unless noted.

## Verdict: CHANGES

The SSRF core is solid and the key handling is sound. Nine must-fix items remain. Most are resource-exhaustion or data-handling problems that matter on a public, open-sign-up, small shared VPS.

## Must-fix

1. `audit.py:61-75`, `audit.py:215-240`. The audit middleware records every mutating call outside `SKIP_PATH_PREFIXES`. That includes `POST /llm/v1/chat/completions` and `POST /llm/v1/embeddings`.
   - Exploit or effect: the whole prompt body (up to 1 MB, scrubbed only by field name) is saved in `audit_logs.payload` on every call. This contradicts "prompts are never logged or stored". It also writes a large row per call, so a rate-limit-free paid workspace can bloat the DB.
   - Fix: add `/llm/v1` to `SKIP_PATH_PREFIXES`. Also add `^/workspaces/[^/]+/llm-providers` to `_SECRET_ROUTES` in `redaction.py:59`.
   - Also verify that `BaseHTTPMiddleware` wrapping an SSE stream still cancels the generator when the client disconnects. This needs a real-disconnect test, not a mock.

2. `upstream.py:648-652`, `gateway.py:296-316`. A stream has no byte cap and its deadline is only checked after a chunk is yielded.
   - Exploit: the attacker owns a public "custom" provider. It sends `: keepalive\n` or Anthropic `ping` events every 50 s. `_sse_events` drops those lines and `feed()` returns `[]`, so the loop body never runs and `llm_ep_max_stream_seconds` is never evaluated. One connection is held forever (slot, client, socket).
   - Exploit: the same server sends one 2 GB `data:` line with no newline. `aiter_lines` buffers it without limit and the API is OOM-killed. `MAX_RESPONSE_BYTES` only covers the non-stream path.
   - Fix: wrap the iteration in `asyncio.timeout(deadline - now)`, cap the line length and total streamed bytes (for example 8 MB), and abort with `UpstreamFailure("too_large")`.

3. `upstream.py:95`. The DNS check runs in `anyio.to_thread.run_sync(check_host, ...)`.
   - By default this is non-cancellable, so `asyncio.timeout(first_byte/timeout)` does not fire until `getaddrinfo` returns. The pool is the default anyio limiter (40 tokens), shared with every sync FastAPI handler.
   - Exploit: the attacker points `base_url` at a name whose authoritative server never answers. Each call or test ties up a thread for 10-30 s. Around 40 parallel calls (8 per workspace, and workspaces are free to create) freeze the whole API.
   - Fix: use a dedicated `CapacityLimiter` (about 8) with `abandon_on_cancel=True`, plus a hard resolve timeout. Also add a global cap on calls in flight (see item 6).

4. `demo.py:141-183`. Demo accounts are not blocked from the provider and endpoint management routes.
   - The prefix rule `("POST", "/llm/")` covers the gateway. It does not cover `/api/v1/workspaces/{id}/llm-providers` (POST), `/workspaces/{id}/llm-providers/test`, `PATCH /llm-providers/{id}`, `PUT /workspaces/{id}/llm-prices` or `POST /workspaces/{id}/llm-endpoints`.
   - Exploit: a demo user is owner of their workspace, so `_require_admin` passes. They get the `/models` probe with free port and DNS scanning, which the existing `_CONNECT` restriction exists to stop.
   - Fix: add all of these routes to `RESTRICTED_ROUTES` with the `_CONNECT` or `_LLM` reason.

5. Reservation and slot leaks in `gateway.py` and `upstream.py`.
   - `upstream.py:343-349`, `356`, `383`: `to_anthropic_body` assumes shapes. `tool_calls:[1]`, `tools:["x"]` and `response_format:"x"` raise `AttributeError`. `_run_plain` (`gateway.py:216-267`) only handles `UpstreamFailure` and `CancelledError`. The error goes straight to `finally: release()`, so `core.finalize` never runs and `reserved_micro` stays held for the rest of the month.
   - Exploit: any non-viewer member sends N malformed requests and exhausts the endpoint's monthly budget (402 for the whole workspace).
   - Fix: catch `Exception` in `_run_plain` and finalize as an error, and validate the request shape (return 400).
   - `gateway.py:343-363`: in the stream `finally`, if `core.finalize` raises (pool timeout, or Integer overflow on `input_tokens` from an upstream-supplied `usage` with huge values), `release()` is skipped. The concurrency slot leaks permanently in-process and the reservation is never released.
   - Fix: use `try/finally` for `release()`, and clamp token counts to a sane maximum (for example 10^9) before `cost_for` and the DB write (`gateway.py:299-302`, `349-352`).
   - `gateway.py:402-406`: `StreamingResponse` is returned with the client, stream, slot and reservation owned by the generator. If the generator is never iterated (disconnect or cancel before the first `__anext__`), none of it is cleaned up and the upstream connection stays open.
   - Fix: add a cleanup path that does not depend on the generator body starting, for example a `background` task or opening the stream inside the generator.

6. `core.py:216-218`, `upstream.py:34`. The only concurrency caps are per workspace (8) and per key (4). There is no global cap and no per-user cap, and `MAX_RESPONSE_BYTES` is 16 MB.
   - Exploit: with open sign-up, one person makes 50 workspaces and runs 8 concurrent calls in each. Every call to the attacker's server returns a 16 MB JSON object (`_read_capped`, then `b"".join`, `json.loads`, `JSONResponse`). That is hundreds of MB to GB of RAM on a small VPS.
   - Fix: add a global `llm_ep_max_concurrent_total` and a per-user cap. Lower the non-stream cap (for example 2-4 MB; embeddings need more only for large `input`). Keep the cap configurable.

7. `manage.py:686-688`. `endpoint_usage` loads every usage row of the window (up to 90 days) as ORM objects, then aggregates in Python. `llm_usage` has no retention or purge anywhere in the diff.
   - Exploit: a free workspace (20/min x 2 endpoints) writes about 57k rows per day. Any member opens the 90-day chart and the API loads millions of rows and is OOM-killed. A paid workspace with no rate limit does worse.
   - Fix: aggregate with `GROUP BY date(created_at)` and `SUM`/`COUNT` in SQL (and a percentile query or a cap for latency). Add a retention job (for example 90 days) for `llm_usage`.

8. Migration `20261123_1500_a7c3e5b9d214`, `models.py:413,417`. `llm_endpoints.primary_provider_id` and `fallback_provider_id` use `ondelete="RESTRICT"`, while `llm_providers.workspace_id` and `llm_endpoints.workspace_id` are both `CASCADE`.
   - On Postgres, RESTRICT is checked immediately and cannot be deferred. Deleting a workspace (or a user's data, if it cascades) can fail when the provider rows are removed before the endpoints.
   - Fix: use the default `NO ACTION` (checked at the end of the statement), since the app-level "in use" check already exists. Confirm on Postgres. SQLite tests will not reveal this.

9. `upstream.py:182`, `manage.py:253`. `PUBLIC_KINDS` (openai, anthropic, gemini, deepseek) trusts the upstream error text, but `base_url` may be any public host for those kinds (the `create_provider` and `update_provider` `base_url` is not forced to the preset host).
   - Exploit: create a provider of kind `openai` with `base_url=https://any-public-host/x`. The 4xx JSON `error.message` (300 chars) comes back to the caller in `llm_upstream_rejected.detail`. That is a response-reflection channel for arbitrary public JSON APIs.
   - Fix: only pass the message through when the URL host equals the preset's host, or drop the message.

## Should-fix (not blocking)

- `manage.py:334-376`, `upstream.py:163`. The test endpoint is a port, DNS and timing oracle, reachable by any workspace admin on a free account. It is limited to 20 per 300 s per user, so one person with several accounts can scan.
  - `reason: blocked_address` versus `dns` tells whether an internal name (`db`, `redis`, docker service names) exists.
  - Any port on public IPs (including the VPS's own public IP) is allowed. Anyone can reach a public port anyway, but it makes the VPS an abuse source.
  - Recommended: collapse `blocked_address` and `dns` into one `unreachable`. On hosted deployments restrict ports to 443 (80 only if http is explicitly allowed) unless the host is on `PYCARET_EGRESS_ALLOWED_HOSTS`. Add per-IP and per-workspace limits and require a verified email. The JWT path does not call `_require_verified` here.
- `egress.py:95-121`, `providers.py:57-63`. `validate_base_url` does not reject a query string or fragment, so `https://x/v1?a=` becomes `...?a=/chat/completions`. It is harmless but sloppy. Reject `?` and `#`, and cap the port range.
- `gateway.py:70-73`. `json.loads` of a deeply nested body raises `RecursionError`, which is not caught (`except ValueError`). The response is a 500.
- `upstream.py:242-254`. The OpenAI-protocol path forwards every unknown field of the request. For example `service_tier`, `modalities`, `audio`, `logprobs`, `prediction`, `web_search_options` and vendor extras (vLLM `best_of`, `guided_*`) change the real price versus the estimate. Use an allowlist of fields.
- `manage.py:807`. `delete_price` can leave a budgeted endpoint with an unpriced model, so `cost_for` returns 0 and the budget is never enforced. Re-validate or refuse the delete when a budgeted endpoint depends on the price (`core.py:198`, `82-85`).
- `gateway.py:417-420`. The body is read after auth, while the request session already holds a DB connection (auth did `db.get(User)`). A slow body would hold the connection. nginx buffers the request body by default (`proxy_request_buffering on`), which is why this is not blocking. Keep that default (do not set `proxy_request_buffering off`), or release the session before reading the body.
- `gateway.py:128-138`. `get_rate_limiter(...).hit` is a synchronous call, possibly Redis, inside an async handler. Run it in the threadpool.
- `LlmUsage.user_id` and `api_key_id` have no FK, so pseudonymous ids outlive account deletion. Decide whether that is acceptable for the erasure policy.
- Any non-viewer member of a workspace can call any endpoint, so a writer can spend the admin's provider key. The endpoint budget is the only brake, and it is optional on paid plans. This is by design, but document it.
- `gateway.py:255`. `JSONResponse(res.body)` with `NaN` from upstream raises after the call was already billed and recorded. Sanitize the body or use `SafeJSONResponse`.

## Checked and OK

- SSRF guard:
  - `_AsyncGuardedBackend.connect_tcp` resolves and checks every address, then dials the validated IP. DNS rebinding is covered. TLS keeps SNI and verification on the original host.
  - Redirects are off (`follow_redirects=False`) and 3xx maps to an error. Environment proxies are bypassed because a custom transport is passed. Unix sockets are blocked.
  - The same client factory (`make_client`) serves chat, streaming, embeddings and `probe` (the test connection). I found no call that bypasses it.
  - `check_llm_base_url`: `https` only unless the operator opted in, userinfo refused, and all other schemes refused.
  - IPv4-mapped, NAT64, 6to4 and IPv4-compatible IPv6 addresses are unwrapped and judged as IPv4. Metadata, link-local, unspecified and multicast ranges are blocked even with private egress on. Private ranges are blocked by default (`allow_private_egress=False`).
  - Numeric hostname tricks (`0x7f.1`, decimal integers) are caught at connect time.
  - A name with one public and one private record is refused.
- Keys:
  - Fernet-encrypted (`encrypt` / `decrypt`). `ProviderRead` only exposes `has_api_key`. `ProviderRT.api_key` has `repr=False`.
  - Exceptions are mapped to `reason` words and re-raised `from None`, with no upstream text, so I found no path that logs or echoes a key.
  - The `api_key` field is scrubbed by the audit middleware.
  - Header injection through a key containing CRLF is rejected by h11, so the call fails as `bad_response`.
- Scopes:
  - `llm` is a separate scope (`write` does not expand to it). The three `/llm/v1` routes are overridden to `{"llm"}`.
  - A key with `read`, `write` or `admin` only is refused on the gateway. An `llm`-only key is refused on every other route.
  - A workspace-bound key cannot be pointed at another workspace (`llm_workspace_mismatch`), and `drop_superuser_bypass` still applies.
  - Auth is a Bearer JWT or an API key header, not a cookie, so CSRF is not applicable. A custom `X-Workspace-Id` header would force a CORS preflight anyway.
- Tenant isolation:
  - Every id (endpoint, provider, usage, prices) is resolved and then checked against its workspace (`_require_access`, `_require_admin` or `require_workspace_writer`). Providers on an endpoint are validated against the endpoint's workspace on create and patch. At call time `prepare` re-checks `prov.workspace_id`. `test_provider` checks `row.workspace_id`.
  - Provider management and prices are admin-only. Viewers and `service_account` (without a key) are blocked from calls.
- Budget: reserve is a single atomic conditional `UPDATE`, so there is no race between concurrent calls, and the period rollover is atomic. Settlement is exact on success, and a cancelled stream settles with estimated tokens.
- Streaming behavior:
  - `db.close()` runs before any network call. A sync resolver or other DB work does not hold a connection during a stream.
  - SSE injection is not possible: `json.dumps` escapes newlines, errors are generic in-band events, and the stream ends with `[DONE]`.
- Kill switch: `llm_endpoints_enabled` defaults to `False`. `_enabled()` / `_require_enabled()` are called on every management and gateway route (only the read-only `/llm-endpoints/config` stays open, and it just reports the flag).
- nginx `/llm/v1/`: buffering off for SSE, read timeout 700 s above the 600 s stream cap, `client_max_body_size 2m` above the app's 1 MB cap, same forwarded headers as the other locations.
- Migration: additive create-table only, single head (`f2a6d8c4b1e9` is the current head on `feat/studio-v2`), indexes on `(workspace_id, created_at)` and `(endpoint_id, created_at)`, working downgrade. Only item 8 above applies.
- Playground and snippets (apps/web): assistant text is rendered as React text (`{m.content}`), with no `dangerouslySetInnerHTML` and no markdown renderer. Snippet interpolation uses the endpoint name, which is constrained by `^[a-z0-9][a-z0-9._-]{0,62}$`. The provider key input is `type="password"` with `autoComplete="new-password"` and is never read back. The session JWT is not persisted by the new code.
- Coded errors: new gateway and management errors use `ApiError` with literal codes (en/es catalogue entries are part of the diff). The `/llm/v1` response also carries an OpenAI-style `error.message`.
