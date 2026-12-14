/** Dashboards: versioned documents of panels over governed metrics and saved Ask-your-data queries. */

export type PanelKind = 'kpi' | 'table' | 'bar' | 'line' | 'pie' | 'text';
export type PanelSort = 'value_desc' | 'value_asc' | 'label_asc';
export type DatePart = 'year' | 'quarter' | 'month' | 'day' | 'weekday' | 'hour';

export type DateValue = { last_days: number } | { from?: string; to?: string };

export interface DashboardFilterDef {
  id: string;
  type: 'date_range' | 'categorical';
  label: string;
  column?: string;
  default?: DateValue | string[];
}

export interface DashboardPanelSpec {
  id: string;
  kind: PanelKind;
  title: string;
  width: number;
  height: number;
  /** Text panels only. */
  text?: string;
  data_source_id?: string;
  /** A saved SQL query (set by the saved-queries module through the server-side seam). */
  saved_query_id?: string;
  /** Slug of an approved metric (exclusive with `plan`). */
  metric?: string;
  group_by?: { column: string; part?: DatePart };
  sort?: PanelSort;
  limit?: number;
  /** A saved Ask-your-data query plan. */
  plan?: Record<string, unknown>;
  date_column?: string;
  /** A live number of a deployment (kpi, line and bar panels): no data source. */
  kpi_source?: { deployment_id: string; measure: string; days: number };
}

export interface DashboardSpec {
  title: string;
  description?: string | null;
  filters: DashboardFilterDef[];
  panels: DashboardPanelSpec[];
}

export interface DashboardSummary {
  id: string;
  workspace_id: string;
  name: string;
  current_version: number;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  panel_count: number;
}

export interface DashboardList {
  items: DashboardSummary[];
  can_write: boolean;
  max_dashboards: number | null;
  limits: { panels: number; filters: number };
}

export interface DashboardDetail extends DashboardSummary {
  spec: DashboardSpec;
  note: string | null;
  version?: number;
}

export interface DashboardVersionRow {
  version: number;
  note: string | null;
  created_at: string | null;
  created_by: string | null;
  panel_count: number;
}

export interface PanelError {
  code: string;
  params: Record<string, unknown>;
}

export interface PanelResult {
  id: string;
  kind: PanelKind;
  title: string;
  width: number;
  height: number;
  text?: string;
  error: PanelError | null;
  columns?: string[];
  kinds?: Record<string, string>;
  rows?: unknown[][];
  /** Chart panels: the label column and the numeric series columns. */
  x?: string;
  series?: string[];
  /** KPI panels. */
  value?: number | string | null;
  label?: string | null;
  unit?: string | null;
  currency?: string | null;
  metric?: { slug: string; name: string; version: number } | null;
  skipped_filters?: string[];
  truncated_input?: boolean;
}

export interface RenderFilters {
  date?: DateValue;
  values?: Record<string, string[]>;
}

export interface DashboardRender {
  id: string;
  name: string;
  version: number;
  title: string;
  description: string | null;
  filter_defs: DashboardFilterDef[];
  panels: PanelResult[];
  filters: { date: DateValue | null; values: Record<string, string[]> };
  elapsed_ms: number;
}

export interface DashboardShareRow {
  id: string;
  dashboard_id: string;
  version: number;
  created_at: string | null;
  created_by: string | null;
  expires_at: string | null;
}

export interface DashboardShareCreated extends DashboardShareRow {
  token: string;
  path: string;
  url: string;
}
