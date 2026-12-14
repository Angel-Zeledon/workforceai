## Task 21: Connector reality check (API + tests + CI)

**Do:** Gap analysis Tier 3 item 9 (a), (b), (e) exactly: docker-compose
Postgres + MySQL integration tests behind a pytest marker `integration`
(skipped unless the services are reachable) plus a CI workflow job that starts
them; `respx` transport tests for the HTTP connector and real pagination
(`next` URL in body, `next_page_token`, `Link` header, cursor param) with a
max-pages safety cap; fix the unregistered `s3` kind, the
docstring/allowlist contradiction and the never-busted profile cache. Add a
`maturity: "stable" | "experimental"` field to the connector catalogue the API
exposes (CSV, Excel, Parquet, Postgres, MySQL = stable once their tests pass;
SQL Server, Oracle, BigQuery, Snowflake, HTTP = experimental) and show an
"Experimental" badge in the web connector picker.

