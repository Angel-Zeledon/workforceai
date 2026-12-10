# Task snet: egress and SSRF (DC-3, DC-4, LL-1, LL-2)

- Worktree `.worktrees/sv2-snet`, branch `feat/studio-v2-snet`, base `38ee22fa`. Not pushed, not merged.
- `runs/orchestrator.py` was not touched. No migration.

## Commits

| SHA | What |
|---|---|
| `6a56bf70` | `security/egress.py` (shared guard), new settings, `.env.example`, unit tests |
| `b6175949` | DC-3 and DC-4: HTTP connector, SQL engines, BigQuery, `safe_driver_error` |
| `f9e35cca` | LL-1 and LL-2: LLM settings route, providers, router errors, settings-page hint (en + es), wiring tests, release notes |

## The guard: `services/api/pycaret_server/security/egress.py`

**Address classes**
- **Public** (`is_global`): always allowed.
- **Private** (loopback, RFC 1918, CGNAT `100.64/10`, IPv6 ULA and site-local): allowed only with `PYCARET_ALLOW_PRIVATE_EGRESS=true`.
- **Blocked** (link-local, cloud metadata, multicast, unspecified, reserved, every other non-global range): refused even with the switch on.
- IPv4 addresses embedded in IPv6 (mapped, compatible, NAT64, 6to4) are judged by the IPv4 address they carry.

**Allowlist:** `PYCARET_EGRESS_ALLOWED_HOSTS` takes exact hosts, `*.suffix` patterns and IPs or CIDRs.

**Resolution rule:** a name is refused if any of its addresses is refused. Metadata names (`metadata.google.internal` and similar) are refused without a DNS lookup.

**HTTP clients (`guarded_http_client`)**
- The httpcore network backend re-resolves and re-checks the host inside `connect_tcp`, then dials the validated IP. This defeats DNS rebinding, and TLS still verifies the original host name.
- When an environment proxy routes the request, a request hook checks the target by name first, because the proxy does the dialling.

**SQL engines (`guard_sql_engine`)**
- A SQLAlchemy `do_connect` listener checks the host on every DBAPI connect.
- Postgres and Redshift are pinned to the validated IP through libpq `hostaddr`.
- SQLite and test doubles pass through untouched.

**Errors:** `EgressBlockedError` messages are written by the server. They never include resolved IPs, so the error cannot be used to learn what an internal name resolves to.

## Findings fixed

**DC-3 (SSRF through connectors)**
- **HTTP driver:**
  - Uses the guarded client for every request, redirect and pagination hop, with a scheme and literal-address check on each hop.
  - Sends only GET by default. More methods need `PYCARET_HTTP_CONNECTOR_METHODS`.
  - Refuses hop-by-hop, `Proxy-*` and cloud-metadata headers (`Metadata-Flavor`, `X-aws-ec2-metadata-token` and similar), including when one is set as `auth_header`.
- **SQL:** `_sql_common.make_engine` and `sql_guard.guarded_engine` are both guarded.
- **BigQuery:**
  - `token_uri` must be Google's. The older Google token URIs are rewritten to `https://oauth2.googleapis.com/token`.
  - `universe_domain` must be `googleapis.com`. Otherwise a crafted key could point the API host at `bigquery.<attacker domain>`.

**DC-4 (BigQuery falls back to the server's identity):** a BigQuery connection with no secret is refused. The operator can opt in with `PYCARET_BIGQUERY_ALLOW_ADC=true`, optionally limited to the projects in `PYCARET_BIGQUERY_ADC_PROJECTS`.

**LL-1 (key exfiltration by changing `base_url`):** `PUT /workspaces/{id}/llm/settings` returns 400 when `base_url` changes or is cleared on a row that has a stored key and the request carries no new `api_key`. The check runs before any row is modified.

**LL-2 (SSRF through `base_url`, errors echoed back)**
- At write time `base_url` must be https, carry no credentials, and not be a private or metadata literal or `localhost`. Plain http is accepted only for internal hosts the operator has opened (for example a local Ollama).
- The Anthropic and OpenAI SDKs get the guarded `http_client` and are closed after each call.
- `router.safe_provider_error` returns only the status class, both from test-connection and in stored consultation errors. The full exception stays in the server log.
- `base_url` is capped at 2048 characters.

**Client-facing messages:** `api/connections.safe_driver_error` passes through the server-written `EgressBlockedError` and `BigQueryCredentialError` messages. Each names the setting to change.

## Self-hosted switch

All settings are documented in the root `.env.example` under "Outbound connections":
- `PYCARET_ALLOW_PRIVATE_EGRESS`
- `PYCARET_EGRESS_ALLOWED_HOSTS`
- `PYCARET_HTTP_CONNECTOR_METHODS`
- `PYCARET_BIGQUERY_ALLOW_ADC`
- `PYCARET_BIGQUERY_ADC_PROJECTS`

The settings page shows a hint under "Base URL" (en + es).

## Tests

No test makes a real network call. DNS goes through a fake `egress._getaddrinfo`, `socket.create_connection` raises, the `psycopg` and `pymysql` connects raise, and SQL connects are cut off by a later `do_connect` listener.

**New files**
- `tests/test_egress.py` (47 tests): address classes, policy, allowlist, LLM URL rules, guarded httpx (blocked before dialling, dials the pinned IP, rebinding caught at connect), SQL hook (block, Postgres `hostaddr` pin, switch, SQLite pass-through).
- `tests/test_egress_wiring.py` (33 tests): HTTP driver, SQL engines, Postgres test-connection message, BigQuery `token_uri`, `universe_domain` and ADC, LLM settings for LL-1 and unsafe URLs, providers using the guarded client, a private `base_url` blocked at connect, generic router errors.

**Red before the fix:** 28 of the wiring tests failed, and one more hit the 60 s timeout because the real SDK kept retrying the connection.

**Green after the fix**

| Files | Result |
|---|---|
| egress + wiring | 80 passed |
| http + sql_guard | 537 passed |
| bigquery + llm | all pass (after the fixture fix below) |
| llm_pipeline_suggestion + connections_new_kinds_api | 56 passed |
| postgres + mysql | 16 passed |
| mssql + oracle | 22 passed |
| redshift + snowflake | 22 passed |
| llm_advisories + config_prod | 24 passed |
| bigquery + integration | 46 passed, 20 skipped (no local databases) |

Web: `tsc --noEmit`, eslint on `LLMSettings.tsx`, and the i18n tests (35) pass. The full `src/pages` run: 293 of 300 tests passed. The 7 failures are in `AccountSettings`, `AuthPages` and `tabs`, which this package does not touch. On a rerun 5 of them passed, and the remaining 2 hit the 5 s vitest timeout while other agents were loading the machine. They look like load timeouts, but I have not confirmed this on the base commit. `ruff check` and `ruff format` are clean for every touched file. The one file `ruff format --check` flags is an existing migration I did not touch.

**Existing tests changed**
- `test_llm_pipeline_suggestion`: it asserted that the raw provider text ("provider down") reached the client. It now asserts the generic message and that the raw text is absent.
- `test_datasource_driver_bigquery`: the fixture key gained a valid `token_uri`.
- `test_datasource_integration`: an autouse fixture turns on `ALLOW_PRIVATE_EGRESS`, because those databases run on 127.0.0.1.

## Open items and notes for integration

- **The dev stack needs the switch.** Any dev or self-hosted setup that points a connector at a compose service, `localhost` or a LAN database now needs `PYCARET_ALLOW_PRIVATE_EGRESS=true` or an allowlist entry. I did not edit `compose.yml` or `infra/docker` (sau owns `compose.yml`), so the integrator should decide whether the dev compose sets it.
- **Residual SSRF window (documented):**
  - SQL Server and Oracle (pyodbc, oracledb) and MySQL are checked on every connect but not pinned, so a sub-second DNS-rebinding window remains.
  - With an environment proxy, the HTTP and LLM targets are checked by name only, because the proxy dials them.
  - Snowflake is not guarded: the connector builds the host as `<account>.snowflakecomputing.com`, so the user cannot choose an arbitrary host.
- **Likely merge conflicts with other packages:**
  - sdc: `api/connections.py` (one small hunk near `safe_driver_error`) and `datasources/http_driver.py` (DC-8 byte cap; my edits are in `_build_headers`, `_client` and `_request`).
  - sll and saz: `api/llm.py` (my edits are only in the `upsert_settings` body, a `_same_endpoint` helper and one import).
  - Everyone: the release-notes append point.
- **Not changed:** the `test_connection` message format, `f"{type}: {exc}"`, for SQL and HTTP drivers. The API layer already sanitises it with `safe_driver_error`, and DC-7 belongs to sdc.

## Fix round 1 (review `task-snet-review.md`, FIX_BASE `f9e35cca`)

**Commits**
- `2d184d61`: round-1 fixes.
- `8299cffa`: merge of `feat/studio-v2`.
- `34754f9b`: adapts this package to the merged connection-test classifier (below).

**1. MySQL, SQL Server and Oracle are now pinned.** The `guard_sql_engine` hook rewrites the DBAPI connect args to the IP it just validated, on every connect. IPv4 is preferred when a name has both.
- **MySQL (pymysql):** `cparams["host"]` is the IP. The driver configures no TLS, so there is no certificate name to keep.
- **SQL Server (pyodbc):**
  - Only the first `Server=` segment of the ODBC string is rewritten to `<ip>,<port>`. It must contain exactly the checked host, otherwise the connect fails closed. A `Server=` inside a braced password is never touched.
  - `HostNameInCertificate=<host>` is appended, so `Encrypt=yes` with `TrustServerCertificate=no` still validates the certificate against the name.
  - Limit: `HostNameInCertificate` needs ODBC Driver 18 or later, which is the default driver.
- **Oracle (oracledb):** the TNS `(HOST=<host>)` is replaced by the IP (exactly one occurrence, or fail closed). The connection is plain TCP; the driver does not configure TCPS.
- **Postgres and Redshift:** unchanged (`hostaddr`).
- **Tests:** pins for MySQL, SQL Server and Oracle; a SQL host that rebinds to a private address between connects is refused.

**2. Snowflake is restricted to `*.snowflakecomputing.com`.**
- New `egress.snowflake_host(account)`:
  - The account may only contain `[a-z0-9_-]` labels separated by dots.
  - The host is always `<account>.snowflakecomputing.com`.
  - A `privatelink` label needs `PYCARET_ALLOW_PRIVATE_EGRESS`.
  - The host is resolved and checked like any other.
- `snowflake_driver._connect` passes that host explicitly before it connects.
- Limit: the Snowflake connector resolves the host again itself, so the connection is not pinned. The host can only be Snowflake's.
- China-region `snowflakecomputing.cn` is not supported.

**3. The dead proxy hook is removed.** `guarded_http_client` no longer installs `_precheck`.
- `.env.example`, the docstring and the release notes now say that the HTTP connector and the LLM client do not use `HTTP(S)_PROXY` or `ALL_PROXY`; they need direct outbound access.
- The Snowflake and BigQuery client libraries keep their own proxy handling, because their hosts are fixed.
- Test: with `HTTP(S)_PROXY` set, the guarded client still dials the validated IP directly.

**Minor review items also addressed**
- `.env.example` now says that allowlisted names are trusted with whatever they resolve to, and recommends CIDRs (Minor 1).
- The LLM clients use `follow_redirects=False`, so the key header never follows a redirect to another host (Minor 2).
- Minor 3 (Teredo) and Minor 4 (header denylist) are left as they are.

**Changes forced by the merge**
- `feat/studio-v2` brought in `datasources/connect_errors.py`; drivers now raise from `check_connection`.
- `classify_connect_error` now returns `EgressBlockedError` and `BigQueryCredentialError` messages under the `invalid_config` code. Without this the operator would see "Could not connect" instead of the setting to change. Test added.
- `test_connections_new_kinds_api::test_mysql_connection_lifecycle_needs_no_new_routes` dials 127.0.0.1:1 on purpose to get a refused connection. It now runs with the private-egress switch on, through a fixture that clears the settings cache on teardown.

**Tests after the merge, two files at a time (`PYCARET_TEST_TIMEOUT_FACTOR=3`)**

| Files | Result |
|---|---|
| egress + wiring | 92 passed |
| snowflake + mssql | 26 passed |
| oracle + mysql | 22 passed |
| connect_errors + sql_guard | 531 passed |
| postgres + bigquery | 52 passed |
| llm + llm_pipeline_suggestion | 38 passed |
| integration + redshift | 6 passed, 20 skipped |
| http + connections_new_kinds_api | 65 passed (after the lifecycle-test fix) |

`ruff check` is clean for `services/api`.
