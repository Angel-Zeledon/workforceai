/**
 * Typed calls for the tracking features built on top of runs: compare (2..20
 * runs), reports (versioned documents of live blocks) and imports (from a
 * tracking server or from exported files). Own module so the runs list / run
 * page agent and this one never edit the same file.
 */
import { api } from '@/api/client';
import type { TrackingPoint, TrackingRun } from '@/api/types';

// ───────────────────────────── compare

export interface CompareRun {
  id: string;
  name: string | null;
  status: string;
  /** File names under `confusion_matrices/` (without the folder). */
  confusion_matrices?: string[];
  /** Keys of the run's `system/*` metrics. */
  system_metrics?: string[];
}

/** `GET /tracking/compare?run_id=...` (2..20 runs). */
export interface CompareData {
  runs: CompareRun[];
  attributes?: { key: string; values: (string | number | null)[] }[];
  params: { key: string; values: (string | null)[]; differs: boolean }[];
  metrics: { key: string; values: (number | null)[] }[];
  /** metric -> one series per run (same order as `runs`). */
  series: Record<string, TrackingPoint[][]>;
}

export interface ConfusionPreview {
  kind: 'confusion_matrix';
  labels: string[];
  matrix: number[][];
}

/** Maximum runs the compare endpoint accepts. */
export const MAX_COMPARE_RUNS = 20;

const encodePath = (p: string) => p.split('/').map(encodeURIComponent).join('/');

// ───────────────────────────── search

export interface SearchedRun {
  id: string;
  name: string | null;
  experiment_id: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  parent_run_id: string | null;
  created_by: string;
  params: Record<string, string>;
  tags: Record<string, string>;
  metrics: Record<string, number>;
}

export interface RunSearchBody {
  project_id?: string;
  experiment_ids?: string[];
  filter?: string;
  order_by?: string[];
  max_results?: number;
  page_token?: string;
  view?: 'active' | 'deleted' | 'all';
  include?: ('params' | 'tags' | 'metrics')[];
}

export interface RunSearchResult {
  runs: SearchedRun[];
  next_page_token: string | null;
  total: number;
}

/** Quote a value for the filter language (single quotes, doubled inside). */
export const quoteFilterValue = (v: string): string => `'${v.replace(/'/g, "''")}'`;

// ───────────────────────────── reports

export type ReportBlock =
  | { type: 'markdown'; text: string }
  | {
      type: 'chart';
      run_ids: string[];
      metric: string;
      x: 'step' | 'time';
      smoothing: number;
      log_y: boolean;
    }
  | { type: 'table'; run_ids: string[]; columns: string[] }
  | { type: 'params_diff'; run_ids: string[] }
  | { type: 'scatter'; run_ids: string[]; x: string; y: string }
  | { type: 'parallel'; run_ids: string[]; columns: string[] };

export type ReportBlockType = ReportBlock['type'];

export const REPORT_BLOCK_TYPES: readonly ReportBlockType[] = [
  'markdown',
  'chart',
  'table',
  'params_diff',
  'scatter',
  'parallel',
];

export const MAX_REPORT_BLOCKS = 100;

export interface ReportContent {
  blocks: ReportBlock[];
}

export interface ReportSummary {
  id: string;
  workspace_id: string;
  project_id: string | null;
  title: string;
  current_version: number;
  created_by: string;
  updated_by: string | null;
  created_at: string;
  updated_at: string;
}

/** A report with the content of its current (or the asked) version. */
export interface Report extends ReportSummary {
  content: ReportContent;
  /** Version the content belongs to. */
  version?: number;
  note?: string | null;
}

export interface ReportVersionInfo {
  version: number;
  title: string;
  note: string | null;
  created_by: string;
  created_at: string;
}

export interface ReportVersion extends ReportVersionInfo {
  content: ReportContent;
}

export type ReportExportFormat = 'html' | 'pdf';

/** Column ids of table / parallel blocks and axes of scatter blocks: `params.<key>` or `metrics.<key>`. */
export const paramId = (key: string) => `params.${key}`;
export const metricId = (key: string) => `metrics.${key}`;

// ───────────────────────────── imports

export type ImportKind = 'mlflow' | 'wandb';
export type ImportStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'partial';

export interface ImportJob {
  id: string;
  workspace_id: string;
  project_id: string | null;
  kind: ImportKind;
  /** Server URL for a server import; file names for files. Never a token. */
  source: string;
  status: ImportStatus;
  options: Record<string, unknown>;
  counts: Record<string, number>;
  error: string | null;
  created_by: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface MlflowImportBody {
  url: string;
  token?: string;
  project_id: string;
  experiment_names?: string[];
  max_runs: number;
  include_artifacts: boolean;
  include_models: boolean;
}

export interface WandbImportFiles {
  project_id: string;
  /** CSV export of the runs table. */
  runs_csv?: File | null;
  /** JSON history files (one per run). */
  history?: File[];
}

export function wandbFormData(input: WandbImportFiles): FormData {
  const form = new FormData();
  form.append('project_id', input.project_id);
  if (input.runs_csv) form.append('runs_csv', input.runs_csv);
  for (const f of input.history ?? []) form.append('history', f);
  return form;
}

/** Imports still being worked on (the list polls while any is). */
export const isImportActive = (j: Pick<ImportJob, 'status'>) => j.status === 'queued' || j.status === 'running';

// ───────────────────────────── client

async function saveBlob(blob: Blob, filename: string): Promise<void> {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export const trackingReportsApi = {
  /** 2..20 runs go to the compare endpoint; one run is shaped from its own record. */
  async compare(run_ids: string[]): Promise<CompareData> {
    if (run_ids.length === 1) return trackingReportsApi.singleRun(run_ids[0]!);
    const r = await api.get<CompareData>('/tracking/compare', {
      params: { run_id: run_ids },
      paramsSerializer: { indexes: null },
    });
    return r.data;
  },

  /** A one-run "comparison", so report blocks work with a single run. */
  async singleRun(run_id: string): Promise<CompareData> {
    const [run, pts] = await Promise.all([
      api.get<TrackingRun>(`/tracking/runs/${run_id}`).then((r) => r.data),
      api
        .get<{ metrics: Record<string, TrackingPoint[]> }>(`/tracking/runs/${run_id}/metrics`, {
          params: { max_points: 500 },
        })
        .then((r) => r.data.metrics),
    ]);
    return {
      runs: [{ id: run.id, name: run.name, status: run.status }],
      params: Object.entries(run.params).map(([key, v]) => ({ key, values: [v], differs: false })),
      metrics: Object.entries(run.metrics).map(([key, m]) => ({ key, values: [m.value] })),
      series: Object.fromEntries(Object.entries(pts).map(([k, p]) => [k, [p]])),
    };
  },

  previewFile: (run_id: string, path: string) =>
    api
      .get<ConfusionPreview | { kind: string }>(`/tracking/runs/${run_id}/preview/${encodePath(path)}`)
      .then((r) => r.data),

  searchRuns: (body: RunSearchBody) =>
    api.post<RunSearchResult>('/tracking/runs/search', body).then((r) => r.data),

  // reports
  listReports: (wsId: string) =>
    api.get<ReportSummary[]>(`/workspaces/${wsId}/tracking/reports`).then((r) => r.data),
  createReport: (wsId: string, body: { title: string; project_id?: string | null; content?: ReportContent }) =>
    api.post<Report>(`/workspaces/${wsId}/tracking/reports`, body).then((r) => r.data),
  getReport: (id: string) => api.get<Report>(`/tracking/reports/${id}`).then((r) => r.data),
  /** A PUT is a new version. */
  saveReport: (id: string, body: { title: string; content: ReportContent; note?: string }) =>
    api.put<Report>(`/tracking/reports/${id}`, body).then((r) => r.data),
  deleteReport: (id: string) => api.delete(`/tracking/reports/${id}`).then(() => undefined),
  reportVersions: (id: string) =>
    api.get<ReportVersionInfo[]>(`/tracking/reports/${id}/versions`).then((r) => r.data),
  reportVersion: (id: string, version: number) =>
    api.get<ReportVersion>(`/tracking/reports/${id}/versions/${version}`).then((r) => r.data),
  /** Fetch through the client (bearer token) and hand the file to the browser. */
  async downloadReport(id: string, format: ReportExportFormat, filename: string, version?: number): Promise<void> {
    const r = await api.get<Blob>(`/tracking/reports/${id}/export`, {
      params: { format, ...(version ? { version } : {}) },
      responseType: 'blob',
    });
    const blob = r.data instanceof Blob ? r.data : new Blob([r.data]);
    await saveBlob(blob, `${filename}.${format}`);
  },

  // imports
  importMlflow: (wsId: string, body: MlflowImportBody) =>
    api.post<ImportJob>(`/workspaces/${wsId}/tracking/imports/mlflow`, body).then((r) => r.data),
  importWandb: (wsId: string, input: WandbImportFiles) =>
    api
      .post<ImportJob>(`/workspaces/${wsId}/tracking/imports/wandb`, wandbFormData(input), {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 300_000,
      })
      .then((r) => r.data),
  listImports: (wsId: string) =>
    api.get<ImportJob[]>(`/workspaces/${wsId}/tracking/imports`).then((r) => r.data),
  getImport: (id: string) => api.get<ImportJob>(`/tracking/imports/${id}`).then((r) => r.data),
};
