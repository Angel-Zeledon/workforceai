/**
 * Models trained elsewhere: upload a file, read the sandbox's check report,
 * register it as a model version, then deploy it like any other version.
 * Server: `services/api/pycaret_server/api/model_uploads.py`.
 */
import { api } from '@/api/client';

const enc = encodeURIComponent;

export type ModelUploadFormat =
  | 'onnx'
  | 'pickle'
  | 'xgboost_json'
  | 'xgboost_ubj'
  | 'lightgbm_txt'
  | 'catboost_cbm';

export type ModelTask = 'classification' | 'regression';

export interface ModelUploadWarning {
  code: string;
  params: Record<string, string | number | boolean | null>;
}

export interface ModelUploadReport {
  format?: ModelUploadFormat;
  executable?: boolean;
  framework?: string;
  estimator?: string;
  task?: ModelTask;
  columns?: string[];
  dtypes?: Record<string, string>;
  classes?: (string | number | boolean)[] | null;
  has_proba?: boolean;
  versions?: { installed?: Record<string, string>; file?: Record<string, string> };
  sample?: {
    rows: number;
    from_user: boolean;
    pred?: unknown[];
    proba?: number[][];
  };
  warnings?: ModelUploadWarning[];
  onnx?: { status: string };
  /** `onnx`: the converted ONNX answers like the original and is what serves. */
  served_format?: 'onnx' | 'original';
  network?: string;
  error?: { code: string; params: Record<string, unknown> };
}

export interface ModelUpload {
  id: string;
  workspace_id: string;
  filename: string;
  format: ModelUploadFormat;
  executable: boolean;
  size_bytes: number;
  sha256: string;
  status: 'validated' | 'failed' | 'registered';
  error_code: string | null;
  report: ModelUploadReport;
  has_sample: boolean;
  pipeline_id: string | null;
  registered_model_version_id: string | null;
  created_by: string | null;
  created_at: string | null;
}

export interface ModelUploadFormatOption {
  key: ModelUploadFormat;
  extensions: string[];
  executable: boolean;
  installed: boolean;
  allowed: boolean;
}

export interface ModelUploadOptions {
  formats: ModelUploadFormatOption[];
  pickle_mode: 'sandbox' | 'off';
  can_upload_executable: boolean;
  max_bytes: number;
  max_sample_bytes: number;
  /** 0 = no daily limit. */
  per_day: number;
  used_today: number;
}

export interface ModelUploadDetails {
  task?: ModelTask;
  columns?: string[];
  classes?: (string | number)[];
}

export interface RegisteredUpload {
  upload: ModelUpload;
  pipeline_id: string;
  registered_model_id: string;
  registered_model_version_id: string;
  version: number;
}

export const modelUploadsApi = {
  options: (ws: string) =>
    api.get<ModelUploadOptions>(`/workspaces/${enc(ws)}/model-uploads/options`).then((r) => r.data),
  list: (ws: string) => api.get<ModelUpload[]>(`/workspaces/${enc(ws)}/model-uploads`).then((r) => r.data),
  create: (ws: string, file: File, sample: File | null, details: ModelUploadDetails) => {
    const fd = new FormData();
    fd.append('file', file);
    if (sample) fd.append('sample', sample);
    if (details.task) fd.append('task', details.task);
    if (details.columns?.length) fd.append('columns', JSON.stringify(details.columns));
    if (details.classes?.length) fd.append('classes', JSON.stringify(details.classes));
    return api.post<ModelUpload>(`/workspaces/${enc(ws)}/model-uploads`, fd).then((r) => r.data);
  },
  check: (id: string, details: ModelUploadDetails) =>
    api.post<ModelUpload>(`/model-uploads/${enc(id)}/check`, details).then((r) => r.data),
  register: (
    id: string,
    body: ModelUploadDetails & { name: string; description?: string; project_id?: string },
  ) => api.post<RegisteredUpload>(`/model-uploads/${enc(id)}/register`, body).then((r) => r.data),
  remove: (id: string) => api.delete(`/model-uploads/${enc(id)}`).then(() => undefined),
};

/** "a, b , c" -> ["a", "b", "c"]; one name per comma, blanks dropped. */
export function splitList(text: string): string[] {
  return text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}
