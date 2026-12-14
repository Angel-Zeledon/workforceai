/**
 * Registry and governance closeout: aliases, transfers between workspaces and installations,
 * CI commit statuses, column lineage, OpenLineage, catalog sync and audit streams
 * (see services/api `api/registry_governance.py`, `lineage_governance.py`, `audit_streams.py`).
 */

import { api } from './client';
import { fetchFile } from './downloads';

const enc = encodeURIComponent;

// ───────────────────────────────────────────────────────────── aliases + events

export interface AliasRow {
  alias: string;
  version_id: string;
  version: number | null;
}

export interface RegistryEventNames {
  events: string[];
  ci_events: string[];
}

// ───────────────────────────────────────────────────────────── transfers

export type TransferDirection = 'export' | 'copy' | 'import';
export type TransferValidation = 'none' | 'requested' | 'approved';

export interface ModelTransfer {
  id: string;
  workspace_id: string;
  direction: TransferDirection;
  peer_kind: 'workspace' | 'installation';
  peer_key_id: string | null;
  peer_workspace_id: string | null;
  peer_model_name: string | null;
  peer_version: number | null;
  peer_version_id: string | null;
  local_model_id: string | null;
  local_version_id: string | null;
  bundle_sha256: string | null;
  size_bytes: number | null;
  signature_ok: boolean;
  validation: TransferValidation;
  note: string | null;
  created_at: string | null;
  created_by: string | null;
}

export interface ImportResult {
  model_id: string;
  version_id: string;
  version: number;
  status: string;
  validation: TransferValidation;
  transfer_id: string;
  model_name: string;
}

export type TrustState = 'own' | 'trusted' | 'unknown';

export interface BundleInspection {
  format: string | null;
  model: { name?: string; description?: string | null; tags?: string[] } | null;
  version: { number?: number; status?: string; metrics?: Record<string, number>; deployable?: boolean };
  file: { name?: string; sha256?: string; size_bytes?: number } | null;
  origin: { key_id?: string; workspace_id?: string; model_id?: string; version_id?: string } | null;
  evidence: {
    validated: boolean;
    validations: { state: string; decided_at: string | null }[];
    approvals: { action: string; status: string; required: number; signatures: number }[];
    git_commit: string | null;
  };
  key_id: string;
  signature_valid: boolean;
  signature_error: string | null;
  trust: TrustState;
  requires_validated_source: boolean;
  would_import: boolean;
  bundle_sha256: string;
}

export interface TransferSettings {
  require_validated_source: boolean;
  public_key: { algorithm: string; key_id: string; public_key: string };
  imports_today: number;
}

export interface TrustedKey {
  id: string;
  key_id: string;
  public_key: string;
  label: string;
  created_at: string | null;
}

// ───────────────────────────────────────────────────────────── CI links

export interface CiLink {
  id: string;
  workspace_id: string;
  git_repository_id: string;
  registered_model_id: string | null;
  context: string;
  events: string[];
  enabled: boolean;
  last_at: string | null;
  last_state: string | null;
  last_sha: string | null;
  last_error: string | null;
}

export interface CiLinkCreate {
  git_repository_id: string;
  registered_model_id?: string | null;
  context?: string;
  events?: string[];
  enabled?: boolean;
}

// ───────────────────────────────────────────────────────────── lineage

export interface ColumnNode {
  id: string;
  name: string;
  stage: 'source' | 'derived' | 'prediction' | 'label';
  dtype?: string | null;
  step?: string;
  step_type?: string;
}

export interface ColumnEdge {
  source: string;
  target: string;
  relation: string;
}

export interface ColumnLineage {
  nodes: ColumnNode[];
  edges: ColumnEdge[];
  inputs: string[];
  dropped: string[];
  target: string | null;
  dataset_id: string | null;
  notes: string[];
  truncated: boolean;
  model?: { version_id: string; name: string | null; version: number };
  spec_id?: string | null;
}

export interface ColumnImpact {
  column: string;
  specs: { id: string; name: string; version: number; experiment_id: string }[];
  models: { version_id: string; model: string | null; version: number; status: string }[];
  deployments: { id: string; slug: string; status: string }[];
}

export interface CrossWorkspaceEdge {
  id: string;
  direction: 'in' | 'out';
  kind: TransferDirection;
  peer_kind: 'workspace' | 'installation';
  peer_workspace_id: string | null;
  peer_workspace_name: string | null;
  peer_key_id: string | null;
  peer_model_name: string | null;
  peer_version: number | null;
  local_model_id: string | null;
  local_version_id: string | null;
  validation: TransferValidation;
  at: string | null;
}

export interface OpenLineageEvent {
  eventType: string;
  eventTime: string;
  run: { runId: string };
  job: { namespace: string; name: string };
  inputs: unknown[];
  outputs: unknown[];
  [k: string]: unknown;
}

export interface EmitResult {
  events: number;
  sent: number;
  failed: number;
  error: string | null;
}

// ───────────────────────────────────────────────────────────── catalogs

export type CatalogKind = 'unity_catalog' | 'purview';

export interface CatalogConnection {
  id: string;
  workspace_id: string;
  kind: CatalogKind;
  name: string;
  config: Record<string, string>;
  has_secret: boolean;
  enabled: boolean;
  last_sync_at: string | null;
  last_status: 'ok' | 'error' | null;
  last_error: string | null;
  last_summary: Record<string, number> | null;
}

export interface CatalogCreate {
  kind: CatalogKind;
  name: string;
  config: Record<string, string>;
  secret: string;
  enabled?: boolean;
}

export interface SyncResult {
  status: 'ok' | 'error';
  error: string | null;
  summary: Record<string, number> | null;
}

// ───────────────────────────────────────────────────────────── audit streams

export type SinkKind = 'syslog' | 'http' | 's3';

export interface AuditSink {
  id: string;
  workspace_id: string;
  kind: SinkKind;
  name: string;
  config: Record<string, string | number | null>;
  has_secret: boolean;
  enabled: boolean;
  cursor_at: string | null;
  last_ship_at: string | null;
  last_status: 'ok' | 'error' | null;
  last_error: string | null;
  shipped_total: number;
}

export interface SinkCreate {
  kind: SinkKind;
  name: string;
  config: Record<string, string | number>;
  secret?: string | { access_key_id: string; secret_access_key: string } | null;
  start?: 'now' | 'beginning';
  enabled?: boolean;
}

export interface TestResult {
  ok: boolean;
  error: string | null;
}

export interface ShipResult {
  shipped: number;
  status: string | null;
  error: string | null;
}

// ───────────────────────────────────────────────────────────── client

export const govern2Api = {
  events: () => api.get<RegistryEventNames>('/registry-events').then((r) => r.data),

  aliases: {
    list: (modelId: string) =>
      api.get<AliasRow[]>(`/registered-models/${enc(modelId)}/aliases`).then((r) => r.data),
    set: (modelId: string, alias: string, body: { version_id?: string; version?: number }) =>
      api
        .put<AliasRow[]>(`/registered-models/${enc(modelId)}/aliases/${enc(alias)}`, body)
        .then((r) => r.data),
    remove: (modelId: string, alias: string) =>
      api
        .delete<AliasRow[]>(`/registered-models/${enc(modelId)}/aliases/${enc(alias)}`)
        .then((r) => r.data),
  },

  transfers: {
    list: (workspaceId: string, modelId?: string) =>
      api
        .get<ModelTransfer[]>(`/workspaces/${enc(workspaceId)}/model-transfers`, {
          params: modelId ? { model_id: modelId } : undefined,
        })
        .then((r) => r.data),
    copy: (modelId: string, versionId: string, body: { workspace_id: string; name?: string }) =>
      api
        .post<ImportResult>(
          `/registered-models/${enc(modelId)}/versions/${enc(versionId)}/copy`,
          body,
        )
        .then((r) => r.data),
    /** The signed bundle as a Blob (with the token; a link would skip it). */
    exportBundle: (modelId: string, versionId: string) =>
      fetchFile(`/registered-models/${enc(modelId)}/versions/${enc(versionId)}/bundle`).then(
        (f) => f.blob,
      ),
    inspect: (workspaceId: string, file: File) => {
      const form = new FormData();
      form.append('file', file);
      return api
        .post<BundleInspection>(`/workspaces/${enc(workspaceId)}/model-bundles/inspect`, form, {
          timeout: 0,
        })
        .then((r) => r.data);
    },
    importBundle: (workspaceId: string, file: File, name?: string) => {
      const form = new FormData();
      form.append('file', file);
      return api
        .post<ImportResult>(`/workspaces/${enc(workspaceId)}/model-bundles`, form, {
          params: name ? { name } : undefined,
          timeout: 0,
        })
        .then((r) => r.data);
    },
    settings: (workspaceId: string) =>
      api
        .get<TransferSettings>(`/workspaces/${enc(workspaceId)}/transfer-settings`)
        .then((r) => r.data),
    saveSettings: (workspaceId: string, require_validated_source: boolean) =>
      api
        .put<TransferSettings>(`/workspaces/${enc(workspaceId)}/transfer-settings`, {
          require_validated_source,
        })
        .then((r) => r.data),
    keys: (workspaceId: string) =>
      api.get<TrustedKey[]>(`/workspaces/${enc(workspaceId)}/transfer-keys`).then((r) => r.data),
    addKey: (workspaceId: string, body: { public_key: string; label: string }) =>
      api
        .post<TrustedKey>(`/workspaces/${enc(workspaceId)}/transfer-keys`, body)
        .then((r) => r.data),
    removeKey: (workspaceId: string, keyRowId: string) =>
      api
        .delete<void>(`/workspaces/${enc(workspaceId)}/transfer-keys/${enc(keyRowId)}`)
        .then((r) => r.data),
  },

  ci: {
    list: (workspaceId: string) =>
      api
        .get<CiLink[]>(`/workspaces/${enc(workspaceId)}/registry-ci-links`)
        .then((r) => r.data),
    create: (workspaceId: string, body: CiLinkCreate) =>
      api
        .post<CiLink>(`/workspaces/${enc(workspaceId)}/registry-ci-links`, body)
        .then((r) => r.data),
    patch: (id: string, body: { context?: string; events?: string[]; enabled?: boolean }) =>
      api.patch<CiLink>(`/registry-ci-links/${enc(id)}`, body).then((r) => r.data),
    remove: (id: string) => api.delete<void>(`/registry-ci-links/${enc(id)}`).then((r) => r.data),
    test: (id: string, sha: string) =>
      api.post<TestResult>(`/registry-ci-links/${enc(id)}/test`, { sha }).then((r) => r.data),
  },

  lineage: {
    version: (modelId: string, versionId: string) =>
      api
        .get<ColumnLineage>(
          `/registered-models/${enc(modelId)}/versions/${enc(versionId)}/column-lineage`,
        )
        .then((r) => r.data),
    spec: (specId: string) =>
      api.get<ColumnLineage>(`/pipeline-specs/${enc(specId)}/column-lineage`).then((r) => r.data),
    columnImpact: (workspaceId: string, dataSourceId: string, column: string) =>
      api
        .get<ColumnImpact>(`/workspaces/${enc(workspaceId)}/lineage/column-impact`, {
          params: { data_source_id: dataSourceId, column },
        })
        .then((r) => r.data),
    crossWorkspace: (workspaceId: string) =>
      api
        .get<{ workspace_id: string; edges: CrossWorkspaceEdge[] }>(
          `/workspaces/${enc(workspaceId)}/lineage/cross-workspace`,
        )
        .then((r) => r.data),
    openlineage: (workspaceId: string, params?: { version_id?: string; limit?: number }) =>
      api
        .get<OpenLineageEvent[]>(`/workspaces/${enc(workspaceId)}/lineage/openlineage`, { params })
        .then((r) => r.data),
    emit: (
      workspaceId: string,
      body: { url: string; api_key?: string | null; version_id?: string | null; limit?: number },
    ) =>
      api
        .post<EmitResult>(`/workspaces/${enc(workspaceId)}/lineage/openlineage/emit`, body)
        .then((r) => r.data),
  },

  catalogs: {
    list: (workspaceId: string) =>
      api
        .get<CatalogConnection[]>(`/workspaces/${enc(workspaceId)}/catalog-connections`)
        .then((r) => r.data),
    create: (workspaceId: string, body: CatalogCreate) =>
      api
        .post<CatalogConnection>(`/workspaces/${enc(workspaceId)}/catalog-connections`, body)
        .then((r) => r.data),
    patch: (id: string, body: { name?: string; config?: Record<string, string>; secret?: string; enabled?: boolean }) =>
      api.patch<CatalogConnection>(`/catalog-connections/${enc(id)}`, body).then((r) => r.data),
    remove: (id: string) =>
      api.delete<void>(`/catalog-connections/${enc(id)}`).then((r) => r.data),
    test: (id: string) =>
      api.post<TestResult>(`/catalog-connections/${enc(id)}/test`).then((r) => r.data),
    sync: (id: string) =>
      api.post<SyncResult>(`/catalog-connections/${enc(id)}/sync`).then((r) => r.data),
  },

  sinks: {
    list: (workspaceId: string) =>
      api.get<AuditSink[]>(`/workspaces/${enc(workspaceId)}/audit-sinks`).then((r) => r.data),
    create: (workspaceId: string, body: SinkCreate) =>
      api.post<AuditSink>(`/workspaces/${enc(workspaceId)}/audit-sinks`, body).then((r) => r.data),
    patch: (id: string, body: { name?: string; enabled?: boolean }) =>
      api.patch<AuditSink>(`/audit-sinks/${enc(id)}`, body).then((r) => r.data),
    remove: (id: string) => api.delete<void>(`/audit-sinks/${enc(id)}`).then((r) => r.data),
    test: (id: string) => api.post<TestResult>(`/audit-sinks/${enc(id)}/test`).then((r) => r.data),
    ship: (id: string) => api.post<ShipResult>(`/audit-sinks/${enc(id)}/ship`).then((r) => r.data),
  },
};
