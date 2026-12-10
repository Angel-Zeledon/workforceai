# Review: feat/studio-v2-sdkmcp (d6a3a6f5..1d74eebd, base 83a68a55)

### Spec Compliance
- ✅ Spec compliant: SDK (`mlflow_es`, httpx only), MCP server with 11 tools, stdio + stateless Streamable HTTP, preview-unless-confirm on train/register/deploy, optional `/mcp` mount (default off), deprecated `pycaret_client` shim.
- ⚠️ Not verified from diff: the 3-minute in-process integration test and the SDK suite were not re-run (instructions: do not re-run suites). Ran `packages/mcp-server/tests`: 20 passed in 39 s, no warnings.
- ⚠️ `X-Request-ID`, per-IP rate limiting and audit-log IP behaviour of loopback `/mcp` calls not checked (see Important 2).

Checks run
- Spot-checked 5 SDK routes against the routers. All match: `POST /runs/{id}/trials/{tid}/promote` (runs.py:889), `GET /deployments/{id}/drift-reports?limit=` (drift.py:173), `POST /deployments/{slug}/predict` (deployments.py:827), `POST /workspaces/{id}/data-sources/upload-parquet` (data_sources.py:437), `POST /experiments/{id}/runs` (runs.py:132).
- uv.lock: the added packages are mcp, mcp-types, httpx2, httpcore2, httpx2-jsfetch, sse-starlette, opentelemetry-api, truststore, pywin32. torch, tensorflow and keras were already in the lock; nothing new is pulled by this branch.

### Strengths
- Credential handling is per request. `bearer_from_headers(ctx.headers)` is read inside every tool call, a fresh `Client` is built and closed per call, and there is no server-side key or cache. The platform URL comes only from server env. `BearerRequired` returns a clean 401 with `WWW-Authenticate`. Tests show the key and the JWT forwarded independently on consecutive calls.
- `path` upload is refused over HTTP before any I/O (server.py:339), with a test.
- SDK retry policy is correct. POST is never retried on 500/502/504 or read timeout. 429 and 503 are retried for all methods. `Retry-After` in seconds or as a date wins over backoff, and hints above 60 s raise instead of sleeping. Redirects are never followed with credentials (artifact download hops go bare), which avoids leaking `X-PyCaret-Key`. File uploads use a factory so retries get fresh handles.
- Tool annotations are accurate. Reads are `readOnlyHint`. `predict` is correctly non-read-only (it writes logs) and idempotent. `upload_dataset` has `openWorldHint`. No destructive tools are exposed. Preview paths make zero API calls for train and deploy.
- No new deps on `pycaret-server`. The mount fails fast with an install hint. `add_route("/mcp")` avoids the 307.

### Issues
#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **SSRF guard has a DNS-rebinding TOCTOU gap** (`safe_fetch.py:36-69`). `check_url` resolves with `getaddrinfo`, then httpx resolves the name again at connect time. A hostname with TTL 0 that alternates public and 127.0.0.1 or 169.254.169.254 passes the check and then connects internally. The docstring admits the gap but leaves it open, and the task brief says the server must not fetch internal URLs. This is the main security risk in HTTP mode, and `/mcp` shares the API's network namespace. Fix: pin the connection to the vetted IP, for example a custom httpx transport or `local_address` resolver that connects to the checked address while keeping the original `Host`/SNI, or validate `resp.extensions["network_stream"].get_extra_info("server_addr")` after connect and abort before reading the body. Also set `trust_env=False` so `HTTP(S)_PROXY` cannot make a proxy resolve and fetch a different target than the one checked. Add a test of the full `safe_fetch` redirect path (public hop 302 to 127.0.0.1); only `check_url` is tested today (test_tools.py:240-253).
2. **Prod `/mcp` is documented but not reachable** (README.md:56,65,102, `nginx.ui.conf` untouched). The examples use `https://app.mlflow.es/mcp` as if live. The report notes the nginx route and the image install are follow-ups, but the README does not say so. Add a "self-hosted: enable `PYCARET_MCP_ENABLED` and route `/mcp`" note, or use a placeholder host. In the mounted mode every tool call is a loopback request, so the API sees 127.0.0.1 for every MCP caller. Any per-IP limiter or audit IP (rate_limit_*, AuditLogMiddleware) then buckets all customers together. Verify, and forward the client IP or exempt the loopback caller.
3. **Confirm gate is advisory only.** `confirm=true` is a plain argument, so a model can skip the preview, and `readOnlyHint=false` is the only client-side signal. This is acceptable for the stated design, but the docs and ADR should say "a prompt-level guard, not a security boundary". Scopes and plan quotas are the real guard. Deploy `auth_mode="public"` with `confirm=true` has no extra friction beyond the API's admin check.

#### Minor (Nice to Have)
1. DNS-rebinding/Origin checks are off by default (http_app.py:98-103). Bearer plus a failing CORS preflight makes browser exploitation impractical, but a rejected-`Origin` default (allow only absent or same-origin) costs nothing. The README states the trade-off clearly. Add a test for enabled hosts (421/403).
2. `mcp-remote` example uses `Authorization:Bearer ${MLFLOW_ES_API_KEY}` as one arg containing a space; on Windows (Claude Desktop) this is a known failure mode. Prefer `--header "Authorization:${AUTH_HEADER}"` with `AUTH_HEADER="Bearer pck_..."` in `env` (README.md:101-103).
3. `deploy_model` preview does not validate `pipeline_id` exists or that the slug is free, so the confirm step can still fail. A cheap `get_pipeline` read would make the preview truthful.
4. `_fail` forwards `str(exc)` including API detail to the model. That is useful, but confirm the 5xx bodies never contain stack text; classify 5xx to a generic message.
5. `safe_fetch` buffers up to 200 MB in memory (`b"".join`) inside a worker thread, with a per-request memory multiplier under concurrency. Consider a lower HTTP-mode cap or a spooled temp file.
6. `Content-Length` is not pre-checked, so oversized downloads stream to the cap before failing. Fail fast when the header exceeds `max_bytes`.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** Credential flow, retry semantics, route contracts, annotations and lock are sound and the tests are real. The URL-fetch SSRF guard is incomplete (resolve-then-connect rebinding, proxy env, untested redirect path), and the docs advertise a prod `/mcp` that is not routed. Fix Important 1 and 2 before merge.

## Re-review 1 (commits 363654b3, c133d8f9)

Verdict: APPROVED. No must-fix.

- SSRF: fixed. safe_fetch resolves once per hop, all answers must be global (is_global covers 0.0.0.0, link-local, CGNAT, ULA; v4-mapped unwrapped), connection pinned to the vetted IP with Host header and sni_hostname = original name (cert check on the name), trust_env=False, redirects manual (max 3) and re-vetted, Content-Length + streamed cap + deadline, temp file removed on error and by upload_from_url. Tests cover pinning, redirect to loopback, rebinding, mixed answers, proxy env, size caps, literal IPs.
- /mcp in-process: fixed. Inner requests go straight to the ASGI app; forwarded headers on the inner request are stripped and replaced by the outer request's own proxy headers, scope client = outer peer. Nothing beyond what a direct REST call would allow (still governed by PYCARET_TRUST_FORWARDED_FOR). Test confirms audit ip_address is the caller's.
- Docs: placeholder host (mlflow.example.com) and confirm=true "usability guard, not security" caveat present.
- Minors: Host/Origin validation always on (loopback + configured; test 421); deploy preview now reads pipeline and slug; download_to streams via .part; retry on timeout/transport error/409 only when idempotent method or Idempotency-Key present (create-run and batch send a key, reused across retries).
- Nits (non-blocking): Host header for a literal IPv6 URL is sent unbracketed (only reachable for public literal IPs); download_to follows redirects without credentials only for later hops, first hop carries the key (intended).
- Tests run (worktree venv): mcp safe_fetch+inprocess 12 passed; mcp http_app+tools 25 passed; sdk http+resources 44 passed; api test_mcp_mount completed exit 0 (output tail below).
