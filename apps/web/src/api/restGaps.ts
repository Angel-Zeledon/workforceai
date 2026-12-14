/**
 * Small read and action routes that had no screen: audit-log chain check, emergency
 * overrides of model validation, "my row security", the tool manifest of a deployment,
 * the Python script of a notebook and the key of an external deployment.
 */
import { api } from './client';

export type AuditChainStatus = 'ok' | 'broken' | 'empty';

export interface AuditChainResult {
  scope: string;
  status: AuditChainStatus;
  entries: number;
  verified_from_seq: number | null;
  head: { seq: number; hash: string } | null;
  first_bad: { seq: number; id: string; reason: 'gap' | 'link_mismatch' | 'hash_mismatch' } | null;
  unchained_rows: number;
}

export interface ValidationOverrideRow {
  id: string;
  action: string | null;
  reason: string | null;
  slug: string | null;
  model: string | null;
  pipeline_id: string | null;
  deployment_id: string | null;
  by: { id: string; name: string; email: string } | null;
  at: string | null;
}

export interface MyRowSecurity {
  enforced: boolean;
  role: string;
  attributes: Record<string, string[]>;
  /** Ids of the data sources that filter what I see (empty when nothing filters me). */
  protected_targets: string[];
}

export interface ToolManifest {
  schema_version: string;
  name: string;
  title: string;
  description: string;
  risk: string;
  deployment_id: string;
  workspace_id: string;
  version: string | number | null;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  invoke: { method: string; path: string; auth: string; scope: string };
}

export interface ValidationSummary {
  suites: Array<{
    id: string;
    data_source_id: string;
    data_source_name: string | null;
    name: string;
    enabled: boolean;
    quarantined_open: number;
    last_run: { status: 'pass' | 'warn' | 'fail' | 'error'; created_at?: string | null; stage?: string } | null;
  }>;
  counts: { pass: number; warn: number; fail: number; error: number; never: number };
  usage: {
    suites: number;
    suites_max: number | null;
    runs_today: number;
    runs_per_day_max: number | null;
    quarantined_rows: number;
    quarantined_rows_max: number | null;
  };
}

export const restGapsApi = {
  validationSummary: (wsId: string) =>
    api.get<ValidationSummary>(`/workspaces/${wsId}/validation/summary`).then((r) => r.data),
  auditChain: (wsId: string) =>
    api.get<AuditChainResult>(`/workspaces/${wsId}/audit-chain/verify`).then((r) => r.data),
  validationOverrides: (wsId: string, limit = 100) =>
    api
      .get<ValidationOverrideRow[]>(`/workspaces/${wsId}/validation-overrides`, { params: { limit } })
      .then((r) => r.data),
  myRowSecurity: (wsId: string) =>
    api.get<MyRowSecurity>(`/workspaces/${wsId}/rls/me`).then((r) => r.data),
  toolManifest: (slug: string) =>
    api
      .get<ToolManifest>(`/deployments/${encodeURIComponent(slug)}/tool-manifest`)
      .then((r) => r.data),
  notebookScript: (notebookId: string) =>
    api
      .get<string>(`/notebooks/${notebookId}/export.py`, { responseType: 'text', transformResponse: (d) => d })
      .then((r) => r.data),
  /** Run a serving runtime on a compute pool (Deployment + Service + autoscaler). */
  deployServing: (wsId: string, runtimeId: string, poolId: string) =>
    api
      .put<Record<string, unknown>>(`/workspaces/${wsId}/compute/serving/${runtimeId}`, { pool_id: poolId })
      .then((r) => r.data),
  undeployServing: (wsId: string, runtimeId: string) =>
    api.delete<void>(`/workspaces/${wsId}/compute/serving/${runtimeId}`).then(() => undefined),
  revokeExternalKey: (externalId: string) =>
    api.delete<void>(`/external-deployments/${externalId}/key`).then(() => undefined),
};
