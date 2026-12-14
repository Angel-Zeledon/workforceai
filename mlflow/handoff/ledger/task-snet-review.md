# Review: snet (egress and SSRF guard)

Worktree `sv2-snet`, base 38ee22fa. Read-only review of the diff plus `security/egress.py` and the drivers.

## Findings check

| Item | Result |
|---|---|
| IPv6, mapped (`::ffff:127.0.0.1`), NAT64, 6to4, `::a.b.c.d` | OK. `_unwrap` judges the embedded IPv4; `::1` checked before `is_reserved`. |
| Decimal, octal, hex IPs (`2130706433`, `0177.0.0.1`, `0x7f.1`) | OK. `ipaddress` does not parse them as literals, so they go through `getaddrinfo`, which normalises them and the result is classified. Consistent with what the drivers resolve. |
| `0.0.0.0`, `localhost`, `*.localhost` | OK (blocked always / blocked unless private egress is on). |
| Metadata (169.254.169.254, fd00:ec2::254, metadata.google.internal) | OK. Blocked even with the private switch. Static name list plus link-local and a metadata IP set. |
| DNS rebinding, HTTP driver and LLM clients | OK. `connect_tcp` re-resolves, checks and dials the validated IP; TLS still verifies the original name. |
| DNS rebinding, Postgres and Redshift | OK. `hostaddr` pin (Redshift subclasses Postgres, same `postgresql+psycopg`). |
| DNS rebinding, MySQL and MSSQL | NOT pinned. Checked in `do_connect`, then the driver resolves again (TOCTOU). See Important 1. |
| Snowflake, Oracle | Snowflake is not guarded (connector, no SQLAlchemy). Oracle gets the check but no pin. See Important 1. |
| Redirects | OK. HTTP driver has `follow_redirects=False` with a manual loop and a `check_url` per hop; the LLM client follows redirects, but each hop goes through the guarded backend. |
| BigQuery `token_uri` and `universe_domain` | OK. Pinned to Google, legacy URIs rewritten; no secret means refusal unless `PYCARET_BIGQUERY_ALLOW_ADC`, with an optional project list. |
| LL-1 | OK. Changing or clearing `base_url` on a row with a stored key and no new key gives 400, before any row is touched. No env-key fallback exists in the router, so the stored key only goes to its own endpoint. |
| LL-2 | OK. Write-time check (https, no userinfo, no private literal), guarded client, `safe_provider_error` returns only the status class. |
| `PYCARET_ALLOW_PRIVATE_EGRESS` | Defaults to false (`config.py`), documented in `.env.example`. Settings-page hint added (en + es). |
| Public hosts still work | Yes. Public addresses are always allowed. Exception: proxy-only networks (Important 2). |
| Tests make no real network calls | By design: fake `_getaddrinfo`, `socket.create_connection` raises, DBAPI connects raise. See the run note at the end. |

## Issues

### Critical
None.

### Important
1. **MySQL, MSSQL, Oracle and Snowflake are not pinned (DNS rebinding), and Snowflake is not guarded at all.** `security/egress.py` `guard_sql_engine` (the `_check` closure, about line 400) only pins `hostaddr` for `postgresql`. For the other dialects, `check_host` resolves and the DBAPI resolves again. An attacker-controlled name with a short TTL passes the check and then connects to an internal address. Fix: for `mysql+pymysql` set `cparams["host"] = ips[0]`; for pyodbc/oracledb rewrite the host in the connect args if feasible, or document the residual risk. `datasources/snowflake_driver.py:39-58` never calls the guard; the host is `<account>.snowflakecomputing.com`, so the practical risk is low, but the account string is user-controlled and a check on the derived host (or a regex on `account`) is cheap.
2. **Environment proxies are silently ignored, and the proxy precheck is dead code.** `egress.py` `guarded_http_client` (about line 330): passing `transport=` makes httpx set `allow_env_proxies = trust_env and transport is None` (httpx `_client.py:685`), so `_transport_for_url` always returns the guarded transport and `_precheck` always returns early. Effect: deployments that need `HTTP(S)_PROXY` to reach the internet now fail for the HTTP connector and the LLM client (regression for legitimate public hosts), and the docstring and report describe a proxy path that cannot run. Fix: remove the dead hook and note "proxies are not used" in `.env.example`, or support a proxy explicitly.

### Minor
1. `egress.py` `check_host`/`check_host_static`/`check_ip`: an allowlisted name or CIDR skips the IP check entirely, including metadata and link-local. `*.corp.example` in `PYCARET_EGRESS_ALLOWED_HOSTS` therefore trusts DNS for that zone. This is the operator's choice and matches the docs, but the `.env.example` text should say that allowlisted names are not IP-checked.
2. `llm/providers/anthropic_provider.py` and `openai_provider.py` (`follow_redirects=True`): httpx strips only `Authorization` on a cross-origin redirect, so the Anthropic `x-api-key` header would follow a redirect from the configured host to another public host. The base host is already trusted with the key, but `follow_redirects=False` is safer for an API client.
3. `egress.py` `_unwrap`: Teredo (`2001::/32`) is not unwrapped. Low impact because the embedded address is the relay, not the target.
4. `http_driver.py` `_FORBIDDEN_HEADERS` is a denylist; `X-Forwarded-*` and `Authorization` style spoofing against internal proxies is not covered. Acceptable given GET-only and the egress block.

## Assessment

**Needs fixes** (narrowly: the core guard is sound and the DC-4, LL-1, LL-2 fixes are correct).

Must-fix:
1. Pin the validated IP (or document the TOCTOU) for MySQL, MSSQL and Oracle, and add an egress check for Snowflake (Important 1).
2. Remove the dead proxy precheck, and either support or document that env proxies are ignored (Important 2).

Test run: test_egress.py and test_egress_wiring.py, 80 passed in 307 s (slow, mostly app startup; no network failures seen).
