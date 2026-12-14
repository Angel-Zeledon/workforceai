/** Connector catalogue (gallery), schema browser and the multi-format file endpoints. */
import { api } from './client';
import type { DataSource } from './types';

export type ConnectorGroup = 'files' | 'databases' | 'aws' | 'azure' | 'google' | 'nosql' | 'warehouses' | 'apis';

export type ConnectorFieldType = 'text' | 'number' | 'select' | 'bool' | 'textarea';

export interface ConnectorField {
  key: string;
  type: ConnectorFieldType;
  required?: boolean;
  options?: string[];
  placeholder?: string;
  default?: string;
  advanced?: boolean;
}

export type ConnectorSecret =
  | 'none'
  | 'password'
  | 'token'
  | 'service_account'
  | 'aws_keys'
  | 'azure'
  | 'json';

export type ConnectorCapability = 'sql' | 'browse' | 'describe' | 'incremental' | 'write';

export interface ConnectorSpec {
  kind: string;
  label: string;
  group: ConnectorGroup;
  also_in?: ConnectorGroup[];
  badge: string;
  package?: string | null;
  extra?: string | null;
  license?: string;
  dialect?: string | null;
  fields: ConnectorField[];
  options: ConnectorField[];
  secret: ConnectorSecret;
  secret_optional: boolean;
  capabilities: ConnectorCapability[];
  docs?: string;
  note?: string;
  legacy_form: boolean;
  upload_format?: string | null;
  registered?: boolean;
  available?: boolean;
  missing_package?: string | null;
  maturity?: 'stable' | 'beta' | 'experimental';
}

export interface ConnectorGap {
  kind: string;
  label: string;
  group: ConnectorGroup;
  reason: string;
  detail: string;
  alternative: string;
}

export interface ConnectorCatalog {
  groups: ConnectorGroup[];
  connectors: ConnectorSpec[];
  gaps: ConnectorGap[];
}

export interface DescribedColumn {
  name: string;
  dtype: string;
  nullable?: boolean;
  sample?: unknown;
}

export interface FileInspection {
  format: string;
  compression?: string | null;
  members?: string[];
  sheets?: { name: string; rows: number; columns: number }[];
  detected?: {
    delimiter?: string | null;
    encoding?: string | null;
    decimal?: string | null;
    header_row?: number | null;
  };
  columns: { name: string; dtype?: string }[];
  sample_rows: Record<string, unknown>[];
}

/** Options shared by inspect-file and upload-file (empty values are not sent). */
export interface FileOptions {
  format?: string;
  sheet_name?: string;
  header_row?: string;
  skip_rows?: string;
  delimiter?: string;
  encoding?: string;
  decimal?: string;
  member?: string;
  record_path?: string;
}

function appendOptions(fd: FormData, o: FileOptions) {
  for (const [k, v] of Object.entries(o)) {
    if (v !== undefined && v !== '') fd.append(k, v);
  }
}

export const connectorsApi = {
  catalog: () => api.get<ConnectorCatalog>('/connectors/catalog').then((r) => r.data),
  describe: (workspaceId: string, connectionId: string, table: string) =>
    api
      .get<{ connection_id: string; kind: string; table: string; columns: DescribedColumn[] }>(
        `/workspaces/${workspaceId}/connections/${connectionId}/describe`,
        { params: { table } },
      )
      .then((r) => r.data),
  inspectFile: (workspaceId: string, file: File, options: FileOptions = {}) => {
    const fd = new FormData();
    fd.append('file', file);
    appendOptions(fd, options);
    return api
      .post<FileInspection>(`/workspaces/${workspaceId}/data-sources/inspect-file`, fd)
      .then((r) => r.data);
  },
  uploadFile: (
    workspaceId: string,
    file: File,
    name: string,
    options: FileOptions = {},
    onProgress?: (fraction: number) => void,
    signal?: AbortSignal,
  ) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('name', name);
    appendOptions(fd, options);
    return api
      .post<DataSource>(`/workspaces/${workspaceId}/data-sources/upload-file`, fd, {
        signal,
        onUploadProgress: (e) => {
          if (onProgress && e.total) onProgress(Math.min(1, e.loaded / e.total));
        },
      })
      .then((r) => r.data);
  },
};
