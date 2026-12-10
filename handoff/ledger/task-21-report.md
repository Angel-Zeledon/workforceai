# Task 21 report - connector reality check

Branch feat/studio-v2-t21 (worktree sv2-t21). Status: DONE.

## Commits
- 0faf56ad HTTP connector: real pagination + respx tests (also uv.lock, pyproject deps/marker)
- a9cdacd8 fixes: s3 kind, allowlist, profile cache, maturity catalogue
- 9fb5a2ae Postgres/MySQL integration tests, docker-compose, CI job
- 33b66280 web: Experimental badge

## What changed
- http_driver.py: switched from `requests` to `httpx` (respx only mocks httpx). Pagination via
  `config.pagination.mode` = next_url | next_page_token | cursor | link_header, `max_pages` default 100.
  Exceeding the cap raises (no silent truncation); loop detection; cross-host next URL refused (auth leak).
  introspect/read_full walk all pages. No pagination config = page 1 only (previous behaviour).
- Maturity: `factory.maturity()/catalogue()`; `GET /datasource-kinds` now returns `{kinds, catalogue:[{kind, maturity}]}`.
  Stable: csv_upload, excel_upload, parquet_upload, postgres, mysql. Everything else (sqlserver, oracle, redshift,
  bigquery, snowflake, http) experimental. Postgres/MySQL "stable" is backed by the integration run below.
- Integration tests: services/api/tests/test_datasource_integration.py (marker `integration`, registered in
  services/api/pyproject.toml), infra/docker/docker-compose.integration.yml (ports 55432 / 53306), env overrides
  PYCARET_IT_{PG,MYSQL}_{HOST,PORT}. Skips cleanly if unreachable. CI: job `connectors-integration` in
  .github/workflows/test.yml with postgres:16 + mysql:8.4 service containers; fails if any test is skipped.
- Web: `MaturityBadge` (Connections.tsx) in the New Connection dialog and connection rows; picker gained
  MySQL, SQL Server, HTTP entries so the badge is reachable. Test: ConnectionsMaturity.test.tsx.

## data_sources.py hunks (for merge)
1. Module docstring: kind list sentence (s3 removed, "with a registered driver").
2. `_ALLOWED_KINDS = {...}` replaced by `_UPLOAD_KINDS` + `_registrable_kinds()` (derived from driver registry).
3. New `invalidate_profile_cache()` right after `_PROFILE_CACHE_LOCK`.
4. register route: docstring + allowlist check block (`allowed = _registrable_kinds()`).
5. comment `(postgres, s3, http, ...)` -> `(postgres, http, ...)`.
connections.py: import `invalidate_profile_cache`; call in `refresh_dataset`; `datasource_kinds` returns catalogue.
Decision on s3: no driver exists, so `s3` is no longer registrable (400). Tests that used s3 as a "non-CSV source"
(test_llm, test_llm_advisories, test_phase9_finish) now use http/postgres.

## Verification
- Docker WAS available: ran real containers. `test_datasource_integration.py`: 12 passed (Postgres 16 + MySQL 8.4;
  connection ok/wrong password, list_tables, introspect, read_full with NULLs, custom query, missing table). No driver bugs found.
- test_datasource_driver_http.py: 27 passed. Focused server run (all test_datasource_driver_*, test_connections_new_kinds_api,
  test_llm, test_llm_advisories, test_phase9_finish, test_data_sources_uploads_api): 134 passed.
- ruff check + format --check clean on touched Python. Web: typecheck, lint clean; new vitest 2 passed. `npm test` full and `npm run build` NOT run (machine load).
- FULL SERVER SUITE NOT RUN per controller ruling; to run once on the integrated branch.

## ADR text (append at top of docs/revamp/DECISIONS.md; not edited by me)
**ADR: httpx as runtime dependency, respx as test dependency.** The HTTP datasource driver now uses `httpx` instead of
`requests` so its transport can be mocked with `respx` and so one HTTP client is used. `httpx>=0.27` moves from test-only
to a core dependency of pycaret-server (already present transitively via FastAPI test tooling; small, pure Python).
`respx>=0.21` is added to the `test` extra only. Alternatives: `responses` for `requests` (rejected: the gap analysis
specifies respx and httpx is the modern client).

## Release notes entry (under `## Session 2026-11-11 - Studio v2`)
- FIXED: `s3` data-source kind removed from the register route (no driver existed; profiling returned 400). The register
  route now accepts every registered driver kind except upload kinds, so the docstring and allowlist agree.
- FIXED: dataset profile cache for remote sources is now dropped by `POST /data-sources/{id}/refresh`.
- FIXED/ADDED: HTTP connector paginates (next URL, page token, cursor, Link header) with a `max_pages` cap; it previously
  returned page 1 as the whole dataset. Now uses httpx.
- ADDED: `GET /datasource-kinds` includes a `catalogue` with `maturity` (stable | experimental); the connection picker shows
  an "Experimental" badge. MySQL, SQL Server and HTTP added to the picker.
- TESTS: Postgres and MySQL drivers verified against real servers (marker `integration`, docker-compose + CI job).
- DEPS: httpx promoted to runtime; respx added to test extra.

## Concerns
- Redshift is labelled experimental (not covered by the integration tests) though it reuses the Postgres driver.
- Existing wizard only offers 5 kinds; others still reachable via API only.

---

## Fix round 1

Changes:
1. http_driver.py credential guard: origin = (scheme, lowercased host, effective port), so https->http downgrade and
   different host/port are refused for `next` URLs. `follow_redirects=False`; 3xx followed manually (max 5 hops,
   303 -> GET) with the same origin check; a cross-origin redirect raises and no headers/secrets are sent there.
   One `httpx.Client` per walk (closed in `finally`) using the existing `timeout`. Total wall-clock cap
   `config['max_total_seconds']` (default 300 s) raises a clear error. New tests: scheme downgrade refused,
   cross-host 302 with X-Api-Key refused (other host call_count == 0), same-origin 302 followed with headers,
   redirect loop bounded, `X`/`:443` equals default origin, time budget.
2. `invalidate_profile_cache` now called in `delete_data_source` and `delete_connection` (for every data source
   whose `config.connection_id` is the deleted connection).
3. Text corrections below.
4. `test_missing_table_fails_loudly` now asserts `sqlalchemy.exc.DBAPIError` and that the message names the table.

Command: `uv run --package pycaret-server pytest services/api/tests/test_datasource_driver_*.py
services/api/tests/test_datasource_integration.py services/api/tests/test_connections_new_kinds_api.py -q`
(Postgres + MySQL containers up). Output: first run 1 failed, 120 passed (the old cross-host test matched the old
"different host" message); after updating the match, HTTP driver tests: 33 passed; ruff check and format --check clean.
Full suite not run (controller ruling).

### Corrected ADR text
**ADR: httpx as runtime dependency, respx as test dependency.** The HTTP datasource driver now uses `httpx` instead of
`requests` so its transport can be mocked with `respx`. This is NOT a single HTTP client for the server:
`pycaret_server/webhooks.py` still uses `requests`. `httpx>=0.27` moves from test-only to a core dependency of
pycaret-server; `respx>=0.21` is added to the `test` extra only. Operational note: httpx does not honour
`REQUESTS_CA_BUNDLE`/`CURL_CA_BUNDLE`; deployments with a private CA must set `SSL_CERT_FILE` / `SSL_CERT_DIR` for the
HTTP connector. Rejected alternative: `responses` for `requests` (the gap analysis specifies respx).

### Corrected release-notes lines
- FIXED: `s3` data-source kind removed from the register route (no driver existed). Existing `s3` rows are unaffected
  but remain unusable (profiling still returns 400). The register route now accepts every registered driver kind
  except upload kinds.
- ADDED: HTTP connector never forwards credentials across origins (redirects and `next` URLs must keep scheme, host and
  port) and bounds a paginated walk to 300 s by default.
- Known risk: the HTTP connector has no private/loopback-IP blocklist (SSRF); any workspace member who can create an
  `http` source can make the server request internal addresses.
