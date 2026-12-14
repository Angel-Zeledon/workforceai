/** Science tools: typed client for `/science/catalog` and `/workspaces/{ws}/science/*` (contract: handoff/research/science-tools/api-contract.md). */
import { api } from '@/api/client';

/** A bilingual text from the catalog. */
export interface Bilingual {
  en: string;
  es: string;
}
/** A label in a result block: plain string or bilingual. */
export type Label = string | Bilingual;

export type ParamKind =
  | 'number'
  | 'integer'
  | 'text'
  | 'textarea'
  | 'choice'
  | 'bool'
  | 'expression'
  | 'numbers'
  | 'table'
  | 'column'
  | 'smiles'
  | 'file'
  | 'json';

export interface ParamChoice {
  value: string | number | boolean;
  label: Bilingual;
}

export interface ToolParam {
  name: string;
  kind: ParamKind;
  label: Bilingual;
  help: Bilingual;
  required?: boolean;
  default?: unknown;
  choices?: ParamChoice[];
  min?: number | null;
  max?: number | null;
  table_param?: string | null;
  multi?: boolean;
  unit?: string | null;
}

export interface ScienceArea {
  id: string;
  title: Bilingual;
  help: Bilingual;
}

export interface ScienceTool {
  id: string;
  area: string;
  title: Bilingual;
  summary: Bilingual;
  params: ToolParam[];
  example: Record<string, unknown>;
  heavy?: boolean;
  dependencies?: string[];
}

export interface ScienceCatalog {
  areas: ScienceArea[];
  tools: ScienceTool[];
  optional: Record<string, boolean>;
}

/** `null` = unlimited. */
export interface ScienceLimits {
  seconds: number | null;
  max_seconds: number | null;
  sweep_points: number | null;
  sweep_points_ceiling: number | null;
  saved_reports: number | null;
  saved_reports_used: number;
  history_keep: number | null;
  max_input_mb: number | null;
  max_rows: number | null;
}

export interface DatasetColumns {
  columns: Array<{ name: string; kind: string }>;
  rows: number;
}

export type TableValue =
  | { columns: Record<string, unknown[]> }
  | { dataset_id: string; select: string[] };
export interface FileValue {
  filename: string;
  content_b64: string;
}

export interface TableBlock {
  type: 'table';
  title?: Label;
  columns: Label[];
  rows: unknown[][];
  note?: Label | null;
  truncated?: boolean;
}
export interface ScalarsBlock {
  type: 'scalars';
  title?: Label;
  items: Array<{ label: Label; value: unknown; unit?: string | null }>;
}
export interface PlotSeries {
  name: Label;
  kind: 'line' | 'scatter' | 'bar' | 'step' | 'band';
  x: number[];
  y: number[];
  y_lo?: number[];
  y_hi?: number[];
}
export interface PlotBlock {
  type: 'plot';
  title?: Label;
  series: PlotSeries[];
  x_label?: Label;
  y_label?: Label;
  x_log?: boolean;
  y_log?: boolean;
}
export interface HeatmapBlock {
  type: 'heatmap';
  title?: Label;
  z: number[][];
  x: Array<number | string>;
  y: Array<number | string>;
  x_label?: Label;
  y_label?: Label;
}
export interface EquationBlock {
  type: 'equation';
  label?: Label;
  latex: string;
  mathml?: string;
}
export interface TextBlock {
  type: 'text';
  text: Label;
}
export interface MoleculeBlock {
  type: 'molecule';
  smiles: string;
  svg?: string;
  label?: Label;
}
export type ResultBlock = TableBlock | ScalarsBlock | PlotBlock | HeatmapBlock | EquationBlock | TextBlock | MoleculeBlock;

export interface ScienceResult {
  blocks: ResultBlock[];
  metrics: Record<string, number>;
  warnings: Label[];
}

export interface ScienceRun {
  id: string;
  workspace_id: string;
  tool: string;
  area: string;
  name: string | null;
  params: Record<string, unknown>;
  status: string;
  duration_ms: number;
  result: ScienceResult;
  tracking_run_id: string | null;
  created_by: { id: string; name: string } | null;
  created_at: string;
}

export interface ScienceRunItem {
  id: string;
  tool: string;
  area: string;
  name: string | null;
  metrics: Record<string, number>;
  duration_ms: number;
  tracking_run_id: string | null;
  created_at: string;
  created_by: { id: string; name: string } | null;
}

export interface Paged<T> {
  items: T[];
  total: number;
}

export interface TrackResult {
  tracking_run_id: string;
  experiment_id: string;
  project_id: string;
}

export type SweepMethod = 'grid' | 'lhs' | 'sobol' | 'random';
export type SweepStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type AxisMode = 'values' | 'linear' | 'log';

export interface SweepAxis {
  param: string;
  mode: AxisMode;
  values?: number[];
  start?: number;
  stop?: number;
  count?: number;
}

export interface SweepCreate {
  name: string;
  tool: string;
  base_params: Record<string, unknown>;
  axes: SweepAxis[];
  method: SweepMethod;
  samples?: number;
  seed?: number;
  output_metric: string | null;
  backend: 'local' | 'agents';
}

export interface Sweep {
  id: string;
  name: string;
  tool: string;
  status: SweepStatus;
  backend: 'local' | 'agents';
  method: SweepMethod;
  total: number;
  done: number;
  failed: number;
  axes: SweepAxis[];
  base_params: Record<string, unknown>;
  output_metric: string | null;
  created_by: { id: string; name: string } | null;
  created_at: string;
  finished_at: string | null;
}

export interface SweepPoint {
  index: number;
  params: Record<string, unknown>;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  metrics: Record<string, number>;
  error: { code: string; detail: string; detail_es: string } | null;
}

export interface SweepDetail extends Sweep {
  points: SweepPoint[];
}

export type ReportBlock =
  | { type: 'heading'; text: string }
  | { type: 'text'; text: string }
  | { type: 'equation'; latex: string }
  | { type: 'run'; run_id: string; blocks?: number[] };

export interface ReportItem {
  id: string;
  name: string;
  updated_at: string;
  blocks_count: number;
}
export interface Report {
  id: string;
  name: string;
  blocks: ReportBlock[];
  created_at: string;
  updated_at: string;
}

export type ExportFormat = 'md' | 'tex' | 'html';

const base = (ws: string) => `/workspaces/${ws}/science`;

export const scienceApi = {
  catalog: () => api.get<ScienceCatalog>('/science/catalog').then((r) => r.data),
  limits: (ws: string) => api.get<ScienceLimits>(`${base(ws)}/limits`).then((r) => r.data),
  datasetColumns: (ws: string, id: string) =>
    api.get<DatasetColumns>(`${base(ws)}/datasets/${id}/columns`).then((r) => r.data),

  run: (ws: string, body: { tool: string; params: Record<string, unknown>; name?: string }) =>
    // A tool may run up to its time cap: do not let the default 30 s client timeout cut it.
    api.post<ScienceRun>(`${base(ws)}/run`, body, { timeout: 300_000 }).then((r) => r.data),
  runs: (ws: string, q: { tool?: string; area?: string; limit?: number; offset?: number } = {}) =>
    api.get<Paged<ScienceRunItem>>(`${base(ws)}/runs`, { params: q }).then((r) => r.data),
  getRun: (ws: string, id: string) => api.get<ScienceRun>(`${base(ws)}/runs/${id}`).then((r) => r.data),
  renameRun: (ws: string, id: string, name: string) =>
    api.patch<ScienceRun>(`${base(ws)}/runs/${id}`, { name }).then((r) => r.data),
  removeRun: (ws: string, id: string) => api.delete<void>(`${base(ws)}/runs/${id}`).then((r) => r.data),
  trackRun: (ws: string, id: string, body: { project_id: string; name?: string }) =>
    api.post<TrackResult>(`${base(ws)}/runs/${id}/track`, body).then((r) => r.data),

  createSweep: (ws: string, body: SweepCreate) => api.post<Sweep>(`${base(ws)}/sweeps`, body).then((r) => r.data),
  sweeps: (ws: string) => api.get<Paged<Sweep>>(`${base(ws)}/sweeps`).then((r) => r.data),
  getSweep: (ws: string, id: string) => api.get<SweepDetail>(`${base(ws)}/sweeps/${id}`).then((r) => r.data),
  cancelSweep: (ws: string, id: string) => api.post<Sweep>(`${base(ws)}/sweeps/${id}/cancel`).then((r) => r.data),
  removeSweep: (ws: string, id: string) => api.delete<void>(`${base(ws)}/sweeps/${id}`).then((r) => r.data),
  trackSweep: (ws: string, id: string, body: { project_id: string }) =>
    api.post<TrackResult>(`${base(ws)}/sweeps/${id}/track`, body).then((r) => r.data),

  createReport: (ws: string, body: { name: string; blocks: ReportBlock[] }) =>
    api.post<Report>(`${base(ws)}/reports`, body).then((r) => r.data),
  reports: (ws: string) => api.get<Paged<ReportItem>>(`${base(ws)}/reports`).then((r) => r.data),
  getReport: (ws: string, id: string) => api.get<Report>(`${base(ws)}/reports/${id}`).then((r) => r.data),
  updateReport: (ws: string, id: string, body: { name?: string; blocks?: ReportBlock[] }) =>
    api.patch<Report>(`${base(ws)}/reports/${id}`, body).then((r) => r.data),
  removeReport: (ws: string, id: string) => api.delete<void>(`${base(ws)}/reports/${id}`).then((r) => r.data),
  /** The exported file as a Blob plus the server's file name (from `Content-Disposition`). */
  exportReport: async (ws: string, id: string, format: ExportFormat) => {
    const r = await api.get<Blob>(`${base(ws)}/reports/${id}/export`, { params: { format }, responseType: 'blob' });
    const cd = String(r.headers['content-disposition'] ?? '');
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    return { blob: r.data, filename: m?.[1] ? decodeURIComponent(m[1]) : `report.${format}` };
  },
  latex: (ws: string, latex: string) =>
    api.post<{ mathml: string }>(`${base(ws)}/latex`, { latex }).then((r) => r.data),
};
