/** Integrations: bucket / catalog browsing, Hugging Face and Weights & Biases (REST `integrations`). */
import { api } from './client';
import type { DataSource } from './types';

export interface BrowseEntry {
  name: string;
  path: string;
  size: number | null;
  modified: string | null;
  /** `csv`, `parquet`, ... or `table` for a catalog table; null for an unknown file type. */
  format: string | null;
}

export interface BrowseLevel {
  connection_id: string;
  kind: string;
  /** The folder (or `catalog` / `catalog.schema`) shown; empty at the top. */
  path: string;
  parent: string | null;
  prefixes: { name: string; path: string }[];
  objects: BrowseEntry[];
  next_cursor: string | null;
  /** True when the folder is a Delta table. */
  delta: boolean;
}

export type LicenseClass = 'permissive' | 'conditional' | 'non_commercial' | 'unknown';

export interface HubCard {
  repo_id: string;
  kind: 'dataset' | 'model';
  license: string[];
  license_class: LicenseClass;
  gated: boolean | 'auto' | 'manual';
  private: boolean;
  sha: string | null;
  downloads: number | null;
  likes: number | null;
  tags: string[];
  configs: string[];
  /** Models only: the safe-to-import files and their sizes. */
  files?: { name: string; size: number | null }[];
}

export interface HfDatasetImportBody {
  connection_id?: string | null;
  repo_id: string;
  config_name?: string | null;
  split?: string | null;
  revision?: string | null;
  name?: string | null;
  accept_license?: boolean;
}

export interface HfModelImportBody {
  connection_id?: string | null;
  repo_id: string;
  revision?: string | null;
  name?: string | null;
  accept_license?: boolean;
}

export interface HfModelImported {
  registered_model_id: string;
  version_id: string;
  version: number;
  name: string;
  files: number;
  bytes: number;
  license: string[] | null;
  license_class: LicenseClass;
}

export interface WandbProject {
  name: string;
  entity: string;
}

export interface WandbImportBody {
  connection_id: string;
  entity: string;
  project: string;
  project_id: string;
  experiment_name?: string | null;
  run_ids?: string[] | null;
  limit?: number;
}

export interface RunImportReport {
  source: string;
  imported: number;
  skipped: number;
  failed: number;
  truncated: boolean;
  runs: Record<string, unknown>[];
}

export interface HfPushBody {
  connection_id: string;
  version_id: string;
  repo_id: string;
  format: 'onnx' | 'joblib' | 'bundle';
  license: string;
  private: boolean;
}

export interface HfPushed {
  repo_id: string;
  url: string;
  commit: string | null;
  file: string;
  bytes: number;
  private: boolean;
}

export interface RunExported {
  target: 'wandb' | 'comet';
  url: string | null;
  points: number;
}

export const integrationsApi = {
  browse: (
    workspace_id: string,
    connection_id: string,
    params: { path?: string; cursor?: string | null; limit?: number } = {},
  ) =>
    api
      .get<BrowseLevel>(`/workspaces/${workspace_id}/connections/${connection_id}/browse`, {
        params: {
          path: params.path || undefined,
          cursor: params.cursor || undefined,
          limit: params.limit,
        },
      })
      .then((r) => r.data),
  hfPreview: (
    workspace_id: string,
    body: { connection_id?: string | null; repo_id: string; kind: 'dataset' | 'model'; revision?: string | null },
  ) =>
    api
      .post<HubCard>(`/workspaces/${workspace_id}/integrations/huggingface/preview`, body)
      .then((r) => r.data),
  hfImportDataset: (workspace_id: string, body: HfDatasetImportBody) =>
    api
      .post<DataSource>(`/workspaces/${workspace_id}/integrations/huggingface/datasets/import`, body)
      .then((r) => r.data),
  hfImportModel: (workspace_id: string, body: HfModelImportBody) =>
    api
      .post<HfModelImported>(`/workspaces/${workspace_id}/integrations/huggingface/models/import`, body)
      .then((r) => r.data),
  wandbProjects: (workspace_id: string, connection_id: string, entity?: string) =>
    api
      .get<{ projects: WandbProject[] }>(`/workspaces/${workspace_id}/integrations/wandb/projects`, {
        params: { connection_id, entity: entity || undefined },
      })
      .then((r) => r.data),
  wandbImport: (workspace_id: string, body: WandbImportBody) =>
    api
      .post<RunImportReport>(`/workspaces/${workspace_id}/integrations/wandb/import`, body)
      .then((r) => r.data),
  hfPushModel: (workspace_id: string, body: HfPushBody) =>
    api
      .post<HfPushed>(`/workspaces/${workspace_id}/integrations/huggingface/models/push`, body)
      .then((r) => r.data),
  exportRun: (
    workspace_id: string,
    run_id: string,
    body: { connection_id: string; project: string; entity?: string | null },
  ) =>
    api
      .post<RunExported>(`/workspaces/${workspace_id}/integrations/runs/${run_id}/export`, body)
      .then((r) => r.data),
};
