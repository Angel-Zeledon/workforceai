# Task WD6 report (docs batch D6)

Branch feat/studio-v2-wd6. Pages done (11/11, status: complete): api/overview, api/authentication, api/errors-and-rate-limits, api/pagination-and-idempotency, api/webhooks, sdk/python, mcp/server, self-hosting/backups-and-upgrades, self-hosting/kubernetes, self-hosting/platform-admin, resources/changelog.
Checks: no build run (per brief). Grepped for TODO/brief comments, internal links all resolve to existing en stubs, no MDX-hazard `<` in prose. No content-check script exists in apps/site (only i18n).

## Discrepancies (code wins)
1. Webhooks: deployment.created/deleted/rollback and schedule.failed are accepted as event types but NOTHING fires them (only run.succeeded/failed/cancelled, drift.alert, retrain.decision). Documented as "accepted, not sent yet".
2. Webhooks: no retries, 5 s timeout, single attempt. Headers are X-PyCaret-Event/Delivery/Signature (legacy prefix, kept; unavoidable "PyCaret" in header names). X-PyCaret-Delivery header uuid differs from body delivery_id (two uuid4 calls in webhooks.py _deliver) - likely bug. Test button sends event test.ping (module docstring says run.succeeded).
3. docs/api/README.md omits 402 plan_limit, 413, 415; added. SDK README/docstrings say API keys live under "Settings > API keys"; app is user menu > API keys (Account). SDK batch_predict docstring says key binds file name not contents; server hashes contents.
4. OPERATIONS.md says /readyz "planned"; it exists (SELECT 1). Backup container names in OPERATIONS (pycaret-postgres) differ from mlflowctl (user/db mlflow); documented mlflowctl.
5. Helm chart: infra/README says never installed/verified; no migrate Job, and on a fresh Postgres the API refuses to boot until `pycaret-server migrate` is run -> documented one-off migrate; page carries a staging-first warning. Chart name "pycaret" makes resource names `<release>-pycaret-*`; page recommends fullnameOverride: mlflow. Secret names (pycaret-jwt etc.), image repos and CLI `pycaret-server`, env PYCARET_MCP_* appear literally in code blocks/tables (real identifiers).
6. UI i18n for audit says workspace log at /workspaces/:id/audit but no web route exists; only API documented. UI backup download filename is pycaret-backup-*.tar.gz.
7. Default `mlflowctl` path in cron example uses /opt/mlflow as placeholder.

## Skipped / follow-ups
- Screenshots not added. Changelog written in product language from the Studio v2 block (no dates inside the month).
- Version numbers deliberately left as <version> placeholders.
