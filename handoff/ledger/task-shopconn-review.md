# SHOPCONN security review (branch feat/studio-v2-shopconn, 2026-12-07)

Read-only review of `git diff main...HEAD -- services packages apps/web/src`. Tests were not run (VPS runs shopconn-py2 / shopconn-ci2 still unread).

## What is sound
- SSRF: every request goes through `guarded_http_client` (store_common.py:84), which re-checks and pins the validated IP at connect time (egress.py `_guarded_backend`), so DNS rebinding is covered. `follow_redirects=False`, and any 3xx raises (store_common.py `_checked`). `StoreClient.request` refuses any URL whose origin (scheme, host, port) differs from the base, so a hostile `Link: rel=next` or cursor URL cannot take the token elsewhere (test `test_next_link_on_another_origin_is_refused`). https only (`check_url(..., schemes=("https",))`).
- Shopify host pinning: `shop_host` (shopify_driver.py:30) allows `[a-z0-9-]` only, strips a single `.myshopify.com`, and re-appends it. I tried `a.myshopify.com.evil.com`, `user@host`, `shop:443`, `x/../y`, `evil.com#.myshopify.com`: all fail the regex. HubSpot host is a constant.
- WooCommerce: https only, no userinfo/query/fragment, arbitrary host but guarded as above (private/metadata IPs blocked unless operator opted in).
- Credentials: secrets stay in the existing encrypted workspace-secret path (`_resolve_secret` -> `decrypt_workspace_secret` with workspace check); never put in config; errors are server-written (`StoreApiError` added to `_SERVER_WRITTEN`, no URL/token in messages). Audit middleware scrubs the push body.
- Caps: pages (400), rows (`upload_max_rows`), 64 MB summed over the walk, 300 s deadline, 429 backoff capped at 30 s x 3, repeated-page guard; hitting a cap raises rather than truncating.
- Push endpoint: `require_workspace_writer` + `_require_sql_role` before the connection lookup; dry_run defaults to true and touches nothing; records capped (200, config le=5000) and pydantic max 5000; per-user rate limit (10/h) only on real runs; demo-blocked (`demo.py` RESTRICTED_ROUTES, path matches the route); values validated by `clean_value` (text/number, <=255, no control chars); ids digits-only for Shopify/Woo; Shopify tag values reject commas.
- New kinds added to `SQL_SOURCE_KINDS`, so preview/tables/test/refresh/profile/analyses/prediction-schedules apply the same role gate as SQL kinds.

## test_security_datasources.py::test_dc6_dataset_sample_rows_hidden_from_read_only_roles
The change is safe. The branch does not change `data_refresh.py`; on main an http-kind refresh already goes through `_read_database` -> `read_full` -> `_describe(csv head)`, so the fake driver's 3-row frame is what gets sampled (the old `[{"a": 1}]` expectation came from `introspect` and was stale on main, i.e. the test was already wrong there). The security assertions are intact: the writer gets samples, and the viewer's datasets listing has `sample_rows` removed by `_serialise_dataset(include_samples=False)` (connections.py:889-896) while columns remain. Note for the owner: the refresh response and snapshots of customers/contacts tables now hold real PII samples, gated only by the same role rule as SQL sources (consistent with DC-6).

## MUST
1. Restrict the write-back target field (connections.py:766 `check_field`, store_common.py:202; used at hubspot_driver.py:159, woocommerce_driver.py:130, shopify tag prefix). Today any identifier is accepted, so a member with the SQL role (previously read-only against the customer's system) can overwrite HubSpot core properties (`email`, `lifecyclestage`, `hubspot_owner_id`, `hs_lead_status`) or arbitrary WooCommerce plugin meta keys on up to 200 records per call. Require a fixed prefix (for example `mlflow_`/`pycaret_` forced by the server) or a deny-list of core properties, and add a test that `email` / `hs_*` are refused.

## SHOULD (not blocking)
- store_common.py:83/113 + http_driver.py:199: the 300 s deadline is only checked between requests; httpx timeouts are per read, so a hostile WooCommerce host trickling bytes can hold one worker thread far past the cap. Check the deadline inside the stream loop of `_send_capped` (or pass a total-time guard).
- shopify_driver.py:137 / woocommerce_driver.py:124: `str.isdigit()` accepts non-ASCII digits (e.g. Arabic-Indic); `int(rid)` then raises ValueError, which the endpoint turns into a generic 400 that aborts the run. Use `rid.isascii() and rid.isdigit()`.
- connections.py (push except blocks): when a 401/403/429 aborts mid-run, the already updated count is lost and the caller gets only a 400; return the partial `PushResult` (or include `updated` in the error) so a retry does not double-write unknowingly.
- Push rate limit is per user only; a per-workspace limit would stop several members multiplying the quota against one customer key.

VERDICT: FIX
1. connections.py:766 (+ hubspot_driver.py:159, woocommerce_driver.py:130): constrain the push field name (forced prefix or core-property deny-list) with a test.
