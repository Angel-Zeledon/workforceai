# SHOPCONN report (2026-12-07)

Branch feat/studio-v2-shopconn in .worktrees/sv2-shopconn (from main 2b5700de), 3 commits (api, web, docs). Design: design-shopconn.md.

Built: connection kinds shopify, woocommerce, hubspot (tables orders/customers/products, contacts/companies/deals) on the existing driver, connections, refresh and secrets framework; SSRF-safe egress (guarded client, no redirects, Shopify host pinned, https only), 429 handling, spacing, page/row/byte/time caps; roles (same as SQL kinds); write-back endpoint POST /workspaces/{ws}/connections/{id}/push (dry run default, caps, rate limit, 4 coded errors en+es, demo-blocked); web forms en+es with HelpTip; docs en+es; backend tests with respx and vitest helper tests.

NOT VERIFIED: VPS runs submitted but never read. Labels shopconn-py (pytest: test_store_connectors, test_error_codes, test_public_api, http driver, connect_errors, new_kinds_api, demo, data_refresh, security_datasources, config_env_alias) and shopconn-ci (vpsci ALL). The local vpsfetch poller was reaped for low memory; read /opt/mlflow-es/log-shopconn-py.txt and log-shopconn-ci.txt with vpsfetch.sh. Do not resubmit those labels.

Not done: push UI, OAuth/marketplace, Klaviyo/Holded, Shopify GraphQL (REST used), HubSpot `since`.
Owner decisions: kinds marked experimental; Shopify default api_version 2026-10 to confirm; commit trailers use Sonnet 5.5 per the session attribution (brief says Opus).


## Update 2026-12-07 (fix commit)
Fixed shop_host (bare "x/../y" now rejected; pasted URLs still allowed), stale sample_rows expectation in the DC-6 test (http refresh samples the full 3-row table; the viewer-hidden assertion is unchanged), and added Shopify/WooCommerce/HubSpot to the i18n test product allowlist. Submitted shopconn-py2 and shopconn-ci2, awaiting controller. shopconn-py / shopconn-ci are superseded.

## Update (review MUST)
Push field must start with mymlflow_ (route-level, code connector_push_field_not_allowed, en+es locale strings; applies to HubSpot properties, Woo meta keys and Shopify tag prefixes). Test added. Submitted shopconn-py3 and shopconn-ci3 (web locale changed), awaiting controller. shopconn-py2/ci2 are stale: cancel them.
