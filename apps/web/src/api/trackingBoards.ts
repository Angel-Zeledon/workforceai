/**
 * Typed calls of the tracking boards: saved dashboards of panels (charts over the runs and metrics of a
 * project), threshold alerts on run metrics, and the query route of logged tables. Own module so the
 * runs pages and this one never edit the same file.
 */
import { api } from '@/api/client';

// ───────────────────────────── dashboards

export type PanelType = 'line' | 'scatter' | 'bar' | 'table' | 'parallel' | 'markdown' | 'media';

export interface RunsSpec {
  run_ids: string[];
  experiment_id?: string | null;
  filter?: string | null;
  order_by?: string[];
  limit?: number;
}

interface PanelBase {
  id: string;
  title: string;
  /** Width in grid columns (1 to 3). */
  w: number;
}
export interface LinePanel extends PanelBase {
  type: 'line';
  runs: RunsSpec;
  metrics: string[];
  x: 'step' | 'time';
  smoothing: number;
  log_y: boolean;
}
export interface ScatterPanel extends PanelBase {
  type: 'scatter';
  runs: RunsSpec;
  x: string;
  y: string;
}
export interface BarPanel extends PanelBase {
  type: 'bar';
  runs: RunsSpec;
  metric: string;
}
export interface TablePanel extends PanelBase {
  type: 'table';
  runs: RunsSpec;
  columns: string[];
}
export interface ParallelPanel extends PanelBase {
  type: 'parallel';
  runs: RunsSpec;
  columns: string[];
}
export interface MarkdownPanel extends PanelBase {
  type: 'markdown';
  text: string;
}
export interface MediaPanel extends PanelBase {
  type: 'media';
  runs: RunsSpec;
  path: string;
}
export type Panel = LinePanel | ScatterPanel | BarPanel | TablePanel | ParallelPanel | MarkdownPanel | MediaPanel;

export interface DashboardSummary {
  id: string;
  workspace_id: string;
  project_id: string;
  name: string;
  description: string | null;
  panel_count: number;
  updated_at: string | null;
}
export interface Dashboard extends DashboardSummary {
  panels: Panel[];
}

interface DataBase {
  runs?: { id: string; name: string }[];
  hidden?: number;
  skipped_points?: number;
  error?: string;
}
export interface PanelData extends DataBase {
  series?: { metric: string; run: string; points: [number, number][] }[];
  points?: { id: string; name: string; x: number; y: number }[];
  bars?: { id: string; name: string; value: number }[];
  columns?: string[];
  rows?: { id: string; name: string; values: (string | number | null)[] }[];
  items?: { id: string; name: string; path: string; size: number | null }[];
}
export interface DashboardData {
  panels: Record<string, PanelData>;
}

// ───────────────────────────── alerts

export type AlertOp = 'gt' | 'gte' | 'lt' | 'lte';
export interface AlertChannel {
  kind: 'email' | 'slack' | 'webhook';
  config: { to?: string[]; webhook_url?: string; url?: string };
}
export interface AlertRule {
  id: string;
  name: string;
  metric_key: string;
  op: AlertOp;
  threshold: number;
  consecutive: number;
  project_id: string | null;
  experiment_id: string | null;
  channels: { kind: string }[];
  enabled: boolean;
  last_fired_at: string | null;
}
export interface AlertRuleIn {
  name: string;
  metric_key: string;
  op: AlertOp;
  threshold: number;
  consecutive: number;
  project_id?: string | null;
  experiment_id?: string | null;
  channels: AlertChannel[];
  enabled?: boolean;
}
export interface AlertEvent {
  id: string;
  rule_id: string;
  rule_name: string | null;
  run_id: string;
  metric_key: string;
  value: number;
  step: number;
  status: 'open' | 'resolved';
  opened_at: string | null;
  resolved_at: string | null;
  delivery: Record<string, string>;
}

// ───────────────────────────── tables

export type TableCell = string | number | boolean | null | { type: string; filepath: string };
export interface TablePage {
  columns: string[];
  rows: TableCell[][];
  total: number;
  matched: number;
  offset: number;
}
export interface TableQuery {
  q?: string;
  where?: string[];
  sort?: string;
  desc?: boolean;
  offset?: number;
  limit?: number;
}

const enc = (path: string) => path.split('/').map(encodeURIComponent).join('/');

export const trackingBoardsApi = {
  listDashboards: (ws: string, projectId?: string) =>
    api
      .get<DashboardSummary[]>(`/workspaces/${ws}/tracking/dashboards`, { params: projectId ? { project_id: projectId } : {} })
      .then((r) => r.data),
  createDashboard: (ws: string, body: { project_id: string; name: string; description?: string; panels?: Panel[] }) =>
    api.post<Dashboard>(`/workspaces/${ws}/tracking/dashboards`, body).then((r) => r.data),
  getDashboard: (id: string) => api.get<Dashboard>(`/tracking/dashboards/${id}`).then((r) => r.data),
  saveDashboard: (id: string, body: { name?: string; description?: string; panels?: Panel[] }) =>
    api.put<Dashboard>(`/tracking/dashboards/${id}`, body).then((r) => r.data),
  deleteDashboard: (id: string) => api.delete(`/tracking/dashboards/${id}`).then(() => undefined),
  dashboardData: (id: string) => api.get<DashboardData>(`/tracking/dashboards/${id}/data`).then((r) => r.data),

  listRules: (ws: string) => api.get<AlertRule[]>(`/workspaces/${ws}/tracking/alert-rules`).then((r) => r.data),
  createRule: (ws: string, body: AlertRuleIn) =>
    api.post<AlertRule>(`/workspaces/${ws}/tracking/alert-rules`, body).then((r) => r.data),
  patchRule: (id: string, body: Partial<AlertRuleIn>) =>
    api.patch<AlertRule>(`/tracking/alert-rules/${id}`, body).then((r) => r.data),
  deleteRule: (id: string) => api.delete(`/tracking/alert-rules/${id}`).then(() => undefined),
  listEvents: (ws: string, params: { run_id?: string; rule_id?: string; status?: string } = {}) =>
    api.get<AlertEvent[]>(`/workspaces/${ws}/tracking/alert-events`, { params }).then((r) => r.data),

  table: (runId: string, path: string, query: TableQuery = {}) =>
    api
      .get<TablePage>(`/tracking/runs/${runId}/table/${enc(path)}`, {
        params: query,
        paramsSerializer: { indexes: null },
      })
      .then((r) => r.data),
  packageModel: (runId: string, body: { name: string; path: string; environment_id?: string | null }) =>
    api.post<{ id: string; workspace_id: string; name: string; flavor: string }>(`/tracking/runs/${runId}/model-package`, body).then((r) => r.data),
};
