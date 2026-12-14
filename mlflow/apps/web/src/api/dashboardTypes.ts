/** Dashboards: versioned documents of panels over governed metrics and saved Ask-your-data queries. */

export type PanelKind =
  | 'kpi'
  | 'table'
  | 'bar'
  | 'line'
  | 'pie'
  | 'text'
  | 'scatter'
  | 'area'
  | 'stacked_bar'
  | 'stacked_area'
  | 'combo'
  | 'heatmap'
  | 'funnel'
  | 'gauge'
  | 'map'
  | 'retention';
export type PaletteId = 'default' | 'ocean' | 'forest' | 'sunset' | 'mono' | 'contrast';
export type Tone = 'good' | 'warn' | 'bad' | 'info' | 'muted';
export type FormatOp = 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'ne' | 'between';
export type CalcUnit = 'count' | 'money' | 'percent' | 'other';
export type MapRegion = 'world' | 'us';
export type ClickAction = 'cross_filter' | 'drill';
export type DrillTo = 'dashboard' | 'explore' | 'rows';

export interface FormatRule {
  op: FormatOp;
  value: number | [number, number];
  tone: Tone;
  column?: string;
}

export interface DashboardTheme {
  palette: PaletteId;
  accent?: string;
}

export interface DashboardCalc {
  id: string;
  label: string;
  formula: string;
  decimals?: number;
  unit?: CalcUnit;
}

export interface DrillSpec {
  to: DrillTo;
  dashboard_id?: string;
}

/** A semantic-model source: a model and a request of measures and dimensions. */
export interface PanelSemanticSource {
  model_id: string;
  request: {
    measures: string[];
    dimensions?: Array<{ entity?: string; column?: string; level?: string; hierarchy?: string }>;
    filters?: unknown[];
    order?: Array<{ by: string; direction: 'asc' | 'desc' }>;
    limit?: number;
  };
}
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
  /** A semantic model and a request (measures and dimensions). */
  semantic?: PanelSemanticSource;
  /** A saved pivot of Explore. */
  pivot_id?: string;
  /** Display options (none of them changes which data is read). */
  format?: FormatRule[];
  calc?: string[];
  line_series?: string[];
  gauge?: { min: number; max: number };
  map_region?: MapRegion;
  on_click?: ClickAction;
  drill?: DrillSpec;
  stale_after_hours?: number;
  mobile?: { order?: number; hide?: boolean };
}

export interface DashboardSpec {
  title: string;
  description?: string | null;
  filters: DashboardFilterDef[];
  panels: DashboardPanelSpec[];
  theme?: DashboardTheme;
  calculations?: DashboardCalc[];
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
  /** Gauge: the scale. */
  min?: number;
  max?: number;
  /** Conditional-format tones (never the only signal: the UI adds a text hint). */
  tone?: Tone | null;
  cell_tones?: Array<Array<Tone | null>>;
  point_tones?: Array<Tone | null>;
  line_series?: string[];
  steps?: FunnelStep[];
  points?: ScatterPoint[];
  truncated_points?: boolean;
  heat?: HeatData;
  map_region?: MapRegion;
  regions?: MapRegionValue[];
  unmatched?: number;
  click?: PanelClick;
  freshness?: Freshness;
  semantic_model?: { id: string; name: string; version: number };
  pivot_kind?: string;
  matched_rows?: number;
  mobile?: { order?: number; hide?: boolean };
}

export interface FunnelStep {
  label: string;
  value: number;
  pct_first: number | null;
  pct_prev: number | null;
}
export interface ScatterPoint {
  x: number;
  y: number;
  label: string | null;
}
export interface HeatData {
  x_label: string;
  y_label: string;
  value_label: string;
  xs: string[];
  ys: string[];
  values: Array<Array<number | null>>;
  truncated?: boolean;
  percent?: boolean;
}
export interface MapRegionValue {
  id: string;
  name: string;
  value: number;
}
export interface PanelClick {
  column: string;
  action: ClickAction;
  drill: DrillSpec | null;
}
export interface Freshness {
  as_of: string;
  age_hours: number;
  limit_hours: number | null;
  stale: boolean | null;
  refresh_failed: boolean;
}

/** One cross-filter entry: the values picked on a column and the panel that picked them. */
export interface CrossFilter {
  values: string[];
  /** The panel that picked them (that panel is not filtered by its own pick); absent on a drill from another dashboard. */
  from?: string;
}

export interface RenderFilters {
  date?: DateValue;
  values?: Record<string, string[]>;
  cross?: Record<string, CrossFilter>;
}

export interface DashboardRender {
  id: string;
  name: string;
  version: number;
  title: string;
  description: string | null;
  filter_defs: DashboardFilterDef[];
  panels: PanelResult[];
  filters: { date: DateValue | null; values: Record<string, string[]>; cross?: Record<string, CrossFilter> };
  theme?: DashboardTheme | null;
  calculations?: DashboardCalc[];
  elapsed_ms: number;
}

/** `GET /dashboard-schema`. */
export interface DashboardSchema {
  kinds: PanelKind[];
  grouped_kinds: PanelKind[];
  single_kinds: PanelKind[];
  themes: Array<{ id: PaletteId; label: { en: string; es: string }; colors: string[] }>;
  tones: Record<Tone, string>;
  format_ops: FormatOp[];
  map_regions: MapRegion[];
  calc_functions: string[];
  calc_units: CalcUnit[];
  clicks: ClickAction[];
  drill_targets: DrillTo[];
  export_formats: Array<'png' | 'pdf'>;
  limits: {
    panels: number;
    filters: number;
    calculations: number;
    format_rules: number;
    panel_rows: number;
    stale_hours: number;
  };
}

export interface MapGeometry {
  viewBox: [number, number, number, number];
  features: Array<{ id: string; a3: string; name: string; d: string }>;
}

export interface LocalizedText {
  en: string;
  es: string;
}

export interface DashboardTemplateSlot {
  key: string;
  kinds: string[];
  label: LocalizedText;
}
export interface DashboardTemplate {
  id: string;
  builtin: boolean;
  name: LocalizedText;
  description: LocalizedText;
  slots: DashboardTemplateSlot[];
  panels: unknown;
}
export interface DashboardTemplateList {
  items: DashboardTemplate[];
  max_templates: number | null;
}

export interface PanelRows {
  columns: string[];
  kinds: Record<string, string>;
  rows: unknown[][];
  matched_rows: number;
  truncated: boolean;
}

/** A dashboard comment; `anchor` is `panel:<id>` or `panel:<id>@<x label>` (an annotation). */
export interface DashboardComment {
  id: string;
  target_type: 'dashboard';
  target_id: string;
  anchor: string | null;
  author: { id: string; display_name: string | null; email: string } | null;
  body: string;
  created_at: string;
  edited_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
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
