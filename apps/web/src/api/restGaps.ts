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

export const restGapsApi = {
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
  revokeExternalKey: (externalId: string) =>
    api.delete<void>(`/external-deployments/${externalId}/key`).then(() => undefined),
};
