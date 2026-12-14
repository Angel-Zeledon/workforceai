# BIZFIX-SHOPCONN report (label shopfix), 2026-12-07

Worktree `.worktrees/sv2-shopconn`, branch `feat/studio-v2-shopconn` (was d10f1245, not integrated).
Commits: a11017fe (api + tests), 197cb37f (web), 1b9ef1e6 (docs + start-date label), then after the
controller's answers 951b39db (api: refresh re-checks scopes, data source warnings, setup endpoint) and
c869524d (web + docs). Not pushed.
Runs: shopfix-py2 on c869524d: 1 failed / 23 passed in test_store_connectors (the pagination test's
first-page route also matched the cursor URL -> "repeated page"); test_store_sales 19 passed,
test_error_codes 7, test_security_datasources 31, test_data_refresh 32, test_data_sources_uploads_api 12 passed.
shopfix-ci2: tsc 0, eslint 0, vitest 2 failed / 2079 passed (help/data.shopifyAuth body over 320 chars, en+es).
Fixed in a83fcac6 (cursor URL carries only page_info, two-page intent kept; help bodies 292/300 chars).
Resubmitted **shopfix-py3** (same 6 files) and **shopfix-ci3** (ALL) on HEAD a83fcac6, awaiting the controller.

## Verified against shopify.dev (Shopify docs search + pages, 2026-12-07)
- Since 1 Jan 2026 no custom apps in the admin; apps live in the Dev Dashboard.
- Client credentials grant: `POST https://{shop}/admin/oauth/access_token`, form
  `grant_type=client_credentials, client_id, client_secret`, `expires_in` 86399 (24 h), no refresh
  token (ask again). Only works when app and store are in the same organisation, else
  `shop_not_permitted`.
- Another organisation's store (agency): custom distribution + authorization code grant. Since
  1 Dec 2026 new custom apps must use **expiring offline tokens** (`expiring=1`): access 1 h, refresh
  token 90 days; every refresh returns a new pair (old one retired when the new one is used, max 30 d).
- `read_all_orders` extends `read_orders` beyond 60 days; merchant-org Dev Dashboard apps need no
  approval, partner apps request it under Settings > Access requests. `GET /admin/oauth/access_scopes.json`
  lists the granted scopes.

## Findings -> changes
| Finding | What changed | Commit | Tests |
|---|---|---|---|
| BA-P2 credentials | New `datasources/shopify_auth.py`. Secret stays encrypted text, format detected: `client_id:client_secret` -> client credentials (24 h token, in-process cache, renewed 5 min early); JSON `{"v":1,"mode":"oauth",...}` -> expiring offline token refreshed before expiry and the rotated pair written back to the same Secret (compare-and-swap; secret origin remembered in `decrypt_workspace_secret`); anything else -> pre-2026 admin token (unchanged behaviour). | a11017fe | test_store_sales: token fetched/cached/renewed, legacy token makes no token call, refresh saved back |
| BA-P2 agency flow | `config.auth = "oauth"`. `POST /workspaces/{ws}/connections/{id}/shopify/authorize` -> authorize URL (scopes incl. read_all_orders, signed 10-min state). `GET /api/v1/connectors/shopify/callback`: state, Shopify HMAC, shop match, code exchange with `expiring=1`, saves credential (new Secret if the secret is shared by other connections), redirects to `/workspaces/{ws}/settings/connections?shopify=connected|shopify_error=<code>`. Needs `PYCARET_PUBLIC_BASE_URL` (coded 409 otherwise). | a11017fe | authorize + callback (bad HMAC refused, good one stores tokens), wrong mode, not configured |
| BA-P2 read_all_orders / 60 days | Test connection checks scopes: warning `shopify_orders_limited_60d` (missing read_all_orders) or `shopify_missing_scopes`; status stays ok, the message is kept on the row and shown in amber. `shop_not_permitted` and "not authorized yet/expired" get their own codes. | a11017fe, 197cb37f | route warning test, scope notice unit test, vitest |
| BA-P2 guide | connections.mdx en+es: Dev Dashboard steps, own store vs client's store, redirect URL, 60-day section; UI hint/labels/HelpTip en+es. | 1b9ef1e6, 197cb37f | vitest (copy en/es) |
| BA-P1 / H9 connector side | `datasources/store_orders.py`. Shopify and WooCommerce get `orders` (gross_sales, discounts, returns, net_sales, taxes, shipping, refunded_amount, total_price, currency, cancelled, counts_as_sale, customer_key, email), `order_lines` (product/variant/sku/qty/unit price/discount/net; Shopify also refunded qty and value) and `refunds`. Shopify test orders dropped, tax-inclusive prices netted, cancelled flagged. WooCommerce: guest `customer_id 0` dropped, billing e-mail is the identity; pending/failed/cancelled are `counts_as_sale=false`; trash/draft dropped. `since` on orders = created since (`created_at_min` / `after`). | a11017fe | synthetic payloads: net sales 120-10-45=65, lines sum to order net, refunds row, guests not merged, statuses |
| Controller follow-up (redirect URL) | `GET /api/v1/connectors/shopify/setup` returns `<PYCARET_PUBLIC_BASE_URL>/api/v1/connectors/shopify/callback` (null when unset; never hard-coded). The form (client's store) and the connection row show it to copy; the guide gives the hosted example `https://app.mymlflow.com/...` and says self-hosted installs use their own host. | 951b39db, c869524d | setup endpoint test (self-hosted host, null, 401), vitest redirect hint |
| Controller follow-up (60 days on refresh) | Every refresh (manual or scheduled) of a store source re-checks the scopes and stores the warning on its connection (or clears it; a failed-test message is left alone). Data sources return `warnings` (list + get) from their connection; the data source page shows it in amber. | 951b39db, c869524d | scheduled refresh sets then clears the warning on the source; vitest Datasets |
| Controller follow-up (customer_key) | Kept e-mail first, then id; the guide says guest and account orders with the same e-mail count as one customer, as Shopify does. | c869524d | existing guest tests |
| HubSpot | Not changed: private app tokens are still current and there is no order/60-day premise. | - | - |

## Not done / limits (say so to the owner)
- Reads still use the REST Admin API (legacy, still served for custom apps); GraphQL bulk migration not done.
- Timezone: dates keep the offset Shopify sends (shop time); no conversion to `shop.iana_timezone`.
- WooCommerce returns = refunded money incl. tax/shipping (the order listing has no per-line refunds; reading
  `/orders/{id}/refunds` per order would multiply API calls).
- The customer pack (sv2-custpack) must switch to `net_sales`, `counts_as_sale` and `customer_key` on its side (BA-P1 pack half is another agent's).
- Not verified against a live Shopify/WooCommerce store (connectors remain Experimental).

## Owner decisions applied (controller, 2026-12-07)
1. Redirect URL derived from each install's public address (hosted: https://app.mymlflow.com/api/v1/connectors/shopify/callback), shown in UI and guide.
2. No public mymlflow Shopify app: each install / agency uses its own app.
3. customer_key = lower-case e-mail first, then customer id (documented as intended).
