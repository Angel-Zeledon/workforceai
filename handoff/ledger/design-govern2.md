# design-govern2 (WAVE14, registry and governance closeout)

## What already existed (extended, not duplicated)
- Registry: `api/registry.py` (models, versions, stage, rollback, request-promotion), `RegisteredModelAlias` table and aliases
  through the tracking-compatible API only (`api/tracking_compat_registry.py`), validator gate `validation.may_become_current`.
- Webhooks: `webhooks.fire_event`, subscriptions with `VALID_EVENT_TYPES` (no registry events).
- Git: `GitRepository` (+ secret), `git.service._resolve_pat`; it only pushed exports, never reported status.
- Lineage: `dataval/lineage.py` (workspace graph, impact), dataset schemas in `Dataset.schema_json`, steps in `PipelineSpec.steps_json`.
- Audit: `audit.record_event`, hash chain (`db/audit_chain`), `audit_export` (CSV/JSONL, retention), evidence signing key (Ed25519).
- Comments: `api/comments.py` (experiment, spec, run).

## Decisions
1. One package `pycaret_server/govern2/` (models, events, ci, transfer, columns, openlineage, catalogs, sinks, limits, net).
   Routers: `api/registry_governance.py`, `api/lineage_governance.py`, `api/audit_streams.py`. One migration `e7a1c3b5d9f4`.
2. Registry events come from SQLAlchemy mapper events on version / alias / approval rows, queued on the session and
   delivered after commit on a thread. All seven creation paths and the compat API are covered without touching them.
   Events: `registry.version_created|version_imported|stage_changed|alias_moved|alias_removed|approval_requested|approval_decided`.
3. CI status: `RegistryCiLink` (workspace, optional model, git repository, context, events). Commit comes from version tags
   (`git_commit` ...). GitHub only (commit status API, token from the repository's secret, egress guarded).
4. Transfer: a signed ZIP bundle (manifest + Ed25519 signature + model.bin). Evidence travels inside the signed manifest.
   Import checks signature, hash, trust (own key, or key registered in `transfer_trusted_keys`), optional "source must be validated",
   then creates a `staging` version, never current, and runs the validator gate (opens a validation request). Copy between workspaces
   of one installation uses the same code path. Rows in `model_transfers` are the cross-workspace lineage.
5. Column lineage derived on request from dataset schema + recipe steps + target (no new storage). OpenLineage: own emitter
   (COMPLETE run events with schema, version and columnLineage facets); optional POST to a collector.
6. Catalogs: Unity Catalog (registered model entry, description, aliases) and Purview (Atlas entities, Process with column mapping).
   REST via `govern2.net.client()` (egress guard; swappable `MockTransport` in tests). One-way, on demand.
7. Audit streams: syslog (RFC 5424, UDP/TCP), HTTP JSON / Splunk HEC, S3 Object Lock (boto3 optional, explicit credentials, no ambient).
   At-least-once, ordered, cursor `(created_at, id)`, 5 s lag, scheduler job every `PYCARET_AUDIT_SINK_INTERVAL_SECONDS`.
8. Comments on models and deployments: `comments.project_id` nullable + `workspace_id`; workspace-level access.
9. Evaluation caps: `max_audit_sinks` 2, `max_catalog_connections` 2, `max_model_transfers_per_day` 10.

## Not in scope
SAML SLO (platform branch). Unity Catalog has no public lineage write API: only the model entry is published.
