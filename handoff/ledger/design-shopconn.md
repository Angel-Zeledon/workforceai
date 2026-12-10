# Design: SHOPCONN (Shopify, WooCommerce, HubSpot connectors) - 2026-12-07

Branch feat/studio-v2-shopconn (from main 2b5700de). Market research Ola 2, row 2.

## What
Three new connection kinds `shopify`, `woocommerce`, `hubspot`, built on the existing driver
framework (`datasources/factory.py`, `api/connections.py`, `data_refresh.py`). No new routes are
needed to read: create connection, test, list tables, preview, register as data source (with
snapshot), manual and scheduled refresh already dispatch by `kind`. The refresh scheduler +
"retrain after refresh" already give the weekly re-train acceptance path.
Small write-back ("destination"): `POST /workspaces/{ws}/connections/{id}/push`.
Not built (needs owner call): OAuth / marketplace apps (own keys only, as the research says),
Klaviyo, Holded, a push UI.

## Tables (the "table" the user picks)
- shopify: orders, customers, products (REST Admin API, Link-header pagination, 250/page).
- woocommerce: orders, customers, products (wc/v3, per_page 100, X-WP-TotalPages).
- hubspot: contacts, companies, deals (CRM v3 objects, `after` cursor, 100/page; a default
  property list per object, overridable with `config.properties`).
Nested lists (line items, tax lines) become `<col>_count` columns; objects are flattened with `_`.
Optional `config.since` (ISO date) on Shopify/WooCommerce limits to rows changed since then.

## Config and credentials
- shopify: `shop` (name or `name.myshopify.com`, host is always forced to `*.myshopify.com`),
  `api_version` (YYYY-MM, default 2026-10). Secret: Admin API access token (read scopes).
- woocommerce: `site_url` (https only, no userinfo/query). Secret: `consumer_key:consumer_secret`.
- hubspot: fixed host api.hubapi.com. Secret: private-app token.
Secrets live in the existing encrypted `Secret` row bound by `secret_id` (same as every kind);
never in config. `redact_config` already masks token-like keys.

## Safety
- Egress: every request through `guarded_http_client` (re-resolves, refuses private/metadata
  IPs, dials the validated IP) + `check_url`; redirects are never followed (a redirect is an
  error, so the token never leaves the origin); Shopify host pinned to myshopify.com, HubSpot
  pinned to api.hubapi.com; WooCommerce is user-chosen so it relies on the egress guard.
- Limits: per-response cap (reuses the 64 MB walk cap), `store_connector_max_pages` (400),
  `store_connector_max_total_seconds` (300), row cap = `upload_max_rows`; hitting a cap raises
  (never a silent truncation). Preview/test read one page only.
- Provider rate limits: client-side minimum interval between calls (Shopify 0.5 s, Woo 0.25 s,
  HubSpot 0.11 s) and `429` handling (honours Retry-After up to 30 s, 3 tries, then a clear error).
- Roles: the three kinds join `SQL_SOURCE_KINDS` (viewer cannot refresh/profile: it spends the
  customer's API quota and reads customer data). Writes: editor+, demo blocked.
- Push: `dry_run` default true, max `store_connector_push_max_records` (200) per call, per-user rate
  limit, field name validated, errors per record returned, values only strings/numbers <= 255.

## Push API
`POST /workspaces/{ws}/connections/{id}/push`
body `{target, field, records:[{id, value}], id_property?, dry_run=true}`
- hubspot target `contacts`: sets property `field` (must exist; the user creates it in HubSpot);
  `id_property: "email"` lets `id` be an email.
- shopify target `customers`: adds tag `<field>:<value>`; replaces an earlier tag with the same
  `<field>:` prefix. Needs write_customers.
- woocommerce target `customers`: sets customer meta `field`=value.
Response `{dry_run, total, updated, failed, errors:[{id, error}]}` (<= 20 errors).
Error codes (en+es): connector_push_unsupported, connector_push_too_many_records,
connector_push_invalid_field, connector_push_no_records.

## UI (en + es)
Add the three kinds to the new-connection forms (KIND_SCHEMAS, labels, required keys,
secret label, a "how to get the key" hint with HelpTip), show table pick (existing flow), hide the
SQL query mode (NO_SQL_KINDS). Maturity: experimental (never run against the real services).

## Docs
`apps/site/content/docs/{en,es}/guides/data/connections.mdx`: new section per connector.

## Tests (no network; respx mocks)
drivers (pagination, caps, 429, redirect refusal, auth errors, host pinning, flatten),
push (dry run, each kind), API flow through TestClient with respx, error-code catalogue, vitest
for helpers.

## Open questions for the owner
1. Shopify REST is legacy for new public apps; custom apps still use it. GraphQL later if needed.
2. Default api_version 2026-10 must be confirmed against Shopify's calendar.
3. Push UI and "write after a prediction" automation are not in this task.
