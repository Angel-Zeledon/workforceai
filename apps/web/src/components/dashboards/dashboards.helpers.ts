/** Pure helpers of the dashboard builder: ids, ordering, filter values, chart geometry, number formats. */
import type {
  DashboardFilterDef,
  DashboardPanelSpec,
  DashboardSpec,
  DateValue,
  PanelKind,
  PanelResult,
  RenderFilters,
} from '@/api/dashboardTypes';

export const PANEL_KINDS: PanelKind[] = [
  'kpi',
  'gauge',
  'table',
  'bar',
  'line',
  'area',
  'stacked_bar',
  'stacked_area',
  'combo',
  'pie',
  'funnel',
  'scatter',
  'heatmap',
  'retention',
  'map',
  'text',
];
export const DATA_KINDS: PanelKind[] = PANEL_KINDS.filter((k) => k !== 'text');
/** Kinds drawn from one label column and numbers (a metric grouped by one column). */
export const GROUPED_KINDS: PanelKind[] = ['bar', 'line', 'pie', 'area', 'stacked_bar', 'stacked_area', 'combo', 'funnel', 'map'];
/** One ungrouped value. */
export const SINGLE_KINDS: PanelKind[] = ['kpi', 'gauge'];
/** Kinds a deployment's numbers can feed. */
export const DEPLOYMENT_KINDS: PanelKind[] = ['kpi', 'line', 'bar', 'gauge', 'area'];
/** Kinds that need a plan or a pivot (a metric cannot give them their shape). */
export const PLAN_ONLY_KINDS: PanelKind[] = ['scatter', 'heatmap'];

export function isGrouped(kind: PanelKind): boolean {
  return GROUPED_KINDS.includes(kind);
}
export const WIDTHS = [3, 4, 6, 8, 12] as const;
export const PIE_MAX = 12;
export const MAX_PANELS = 24;

/** A readable, unique panel id (`[a-z0-9][a-z0-9_-]{0,31}`) from a title. */
export function slugId(title: string, taken: Iterable<string>, fallback = 'panel'): string {
  const used = new Set(taken);
  const base =
    title
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 24) || fallback;
  if (!used.has(base)) return base;
  for (let n = 2; n < 1000; n += 1) {
    const candidate = `${base}-${n}`;
    if (!used.has(candidate)) return candidate;
  }
  return `${base}-${used.size + 1}`;
}

export function emptySpec(title: string): DashboardSpec {
  return { title, description: null, filters: [], panels: [] };
}

export function defaultPanel(kind: PanelKind, id: string, sourceId = ''): DashboardPanelSpec {
  if (kind === 'text') return { id, kind, title: '', width: 12, height: 2, text: '' };
  return {
    id,
    kind,
    title: '',
    width: kind === 'kpi' ? 3 : 6,
    height: 2,
    data_source_id: sourceId,
    metric: '',
    ...(isGrouped(kind) ? { group_by: { column: '' } } : {}),
    limit: SINGLE_KINDS.includes(kind) ? 1 : kind === 'pie' ? 8 : 12,
  };
}

/** A copy of `panels` with the one at `index` moved by `delta` (no-op at the ends). */
export function movePanel<T>(panels: readonly T[], index: number, delta: -1 | 1): T[] {
  const to = index + delta;
  const out = [...panels];
  if (index < 0 || index >= out.length || to < 0 || to >= out.length) return out;
  const [item] = out.splice(index, 1);
  out.splice(to, 0, item as T);
  return out;
}

export function replacePanel(panels: readonly DashboardPanelSpec[], panel: DashboardPanelSpec): DashboardPanelSpec[] {
  const i = panels.findIndex((p) => p.id === panel.id);
  return i < 0 ? [...panels, panel] : panels.map((p, k) => (k === i ? panel : p));
}

/** Parse the query-plan textarea: an object, never an array or a scalar. */
export function parsePlan(text: string): { ok: true; plan: Record<string, unknown> } | { ok: false } {
  try {
    const v: unknown = JSON.parse(text);
    if (v && typeof v === 'object' && !Array.isArray(v)) return { ok: true, plan: v as Record<string, unknown> };
  } catch {
    /* fall through */
  }
  return { ok: false };
}

/** What a panel form still lacks before it can be saved; empty when it is complete. */
/** Where a panel's numbers come from: an approved metric, a saved Ask plan, a saved SQL query or a deployment's numbers. */
export type PanelMode = 'metric' | 'plan' | 'query' | 'deployment' | 'semantic' | 'pivot';

export function panelProblems(p: DashboardPanelSpec, mode: PanelMode): string[] {
  const out: string[] = [];
  if (p.kind === 'text') {
    if (!p.text?.trim()) out.push('text');
    return out;
  }
  if (!p.title.trim()) out.push('title');
  if (p.kind === 'retention' && mode !== 'pivot') out.push('retentionPivot');
  if (mode === 'metric' && PLAN_ONLY_KINDS.includes(p.kind)) out.push('planKind');
  if (mode === 'query') {
    if (!p.saved_query_id) out.push('savedQuery');
    if (p.kind === 'pie' && (p.limit ?? 0) > PIE_MAX) out.push('pieLimit');
    return out;
  }
  if (mode === 'semantic') {
    if (!p.semantic?.model_id) out.push('semanticModel');
    else if (!p.semantic.request.measures.length) out.push('semanticMeasures');
    if (p.kind === 'pie' && (p.limit ?? 0) > PIE_MAX) out.push('pieLimit');
    return out;
  }
  if (mode === 'pivot') {
    if (!p.pivot_id) out.push('pivot');
    return out;
  }
  if (mode === 'deployment') {
    const k = p.kpi_source;
    if (!DEPLOYMENT_KINDS.includes(p.kind)) out.push('deploymentKind');
    if (!k?.deployment_id) out.push('deployment');
    if (!k?.measure) out.push('measure');
    if (k && (!Number.isInteger(k.days) || k.days < 1 || k.days > 365)) out.push('days');
    return out;
  }
  if (!p.data_source_id) out.push('source');
  if (mode === 'metric') {
    if (!p.metric) out.push('metric');
    if (isGrouped(p.kind) && !p.group_by?.column) out.push('group');
  } else if (!p.plan) out.push('plan');
  if (p.kind === 'pie' && (p.limit ?? 0) > PIE_MAX) out.push('pieLimit');
  return out;
}

/** The `filters` of a render request: only what the user actually set. */
export function buildFilters(
  defs: readonly DashboardFilterDef[],
  state: { from: string; to: string; lastDays: string; values: Record<string, string> },
): RenderFilters {
  const out: RenderFilters = {};
  const hasDate = defs.some((d) => d.type === 'date_range');
  if (hasDate) {
    const days = Number.parseInt(state.lastDays, 10);
    if (Number.isFinite(days) && days > 0) out.date = { last_days: Math.min(days, 3650) };
    else if (state.from || state.to) {
      out.date = { ...(state.from ? { from: state.from } : {}), ...(state.to ? { to: state.to } : {}) };
    }
  }
  const values: Record<string, string[]> = {};
  for (const d of defs) {
    if (d.type !== 'categorical') continue;
    const list = splitValues(state.values[d.id] ?? '');
    if (list.length) values[d.id] = list;
  }
  if (Object.keys(values).length) out.values = values;
  return out;
}

export function splitValues(text: string): string[] {
  return [...new Set(text.split(',').map((v) => v.trim()).filter(Boolean))].slice(0, 50);
}

export function describeDate(v: DateValue | null | undefined): string {
  if (!v) return '';
  if ('last_days' in v) return String(v.last_days);
  return [v.from ?? '', v.to ?? ''].join(' - ');
}

/** Short number for KPIs and axes; money uses the currency code when there is one. */
export function formatValue(
  v: unknown,
  unit: string | null | undefined,
  currency: string | null | undefined,
  locale: string,
): string {
  if (v === null || v === undefined || v === '') return '-';
  if (typeof v !== 'number' || !Number.isFinite(v)) return String(v);
  try {
    if (unit === 'money' && currency) {
      return new Intl.NumberFormat(locale, { style: 'currency', currency, maximumFractionDigits: 2 }).format(v);
    }
    if (unit === 'percent') {
      return new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(v);
    }
    return new Intl.NumberFormat(locale, { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 2 }).format(v);
  } catch {
    return String(v);
  }
}

export interface Bar {
  label: string;
  value: number;
  /** 0..100 */
  pct: number;
}

/** Rows of a chart panel as bars scaled to the largest absolute value (the first series). */
export function barsOf(p: Pick<PanelResult, 'columns' | 'rows' | 'series'>): Bar[] {
  const cols = p.columns ?? [];
  const idx = cols.indexOf(p.series?.[0] ?? '');
  if (idx < 0) return [];
  const rows = p.rows ?? [];
  const vals = rows.map((r) => (typeof r[idx] === 'number' && Number.isFinite(r[idx]) ? (r[idx] as number) : 0));
  const top = Math.max(0, ...vals.map((v) => Math.abs(v))) || 1;
  return rows.map((r, i) => ({ label: String(r[0] ?? ''), value: vals[i] ?? 0, pct: (Math.abs(vals[i] ?? 0) / top) * 100 }));
}

/** SVG polyline points for a line panel inside a `w` x `h` box, or `null` with fewer than 2 points. */
export function linePoints(bars: readonly Bar[], w: number, h: number, pad = 4): string | null {
  if (bars.length < 2) return null;
  const vals = bars.map((b) => b.value);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = hi - lo || 1;
  return bars
    .map((b, i) => {
      const x = pad + (i / (bars.length - 1)) * (w - 2 * pad);
      const y = h - pad - ((b.value - lo) / span) * (h - 2 * pad);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
}

export interface Slice {
  label: string;
  value: number;
  fraction: number;
  /** SVG path of the wedge in a circle of radius `r` centred on (r, r). */
  path: string;
}

/** Pie wedges; negative and zero values are dropped, a single slice is a full circle. */
export function pieSlices(bars: readonly Bar[], r = 50): Slice[] {
  const items = bars.filter((b) => b.value > 0);
  const total = items.reduce((a, b) => a + b.value, 0);
  if (total <= 0) return [];
  let angle = -Math.PI / 2;
  return items.map((b) => {
    const fraction = b.value / total;
    const next = angle + fraction * 2 * Math.PI;
    let path: string;
    if (fraction >= 0.9999) {
      path = `M ${r} 0 A ${r} ${r} 0 1 1 ${r} ${2 * r} A ${r} ${r} 0 1 1 ${r} 0 Z`;
    } else {
      const p = (a: number) => `${(r + r * Math.cos(a)).toFixed(2)} ${(r + r * Math.sin(a)).toFixed(2)}`;
      path = `M ${r} ${r} L ${p(angle)} A ${r} ${r} 0 ${fraction > 0.5 ? 1 : 0} 1 ${p(next)} Z`;
    }
    angle = next;
    return { label: b.label, value: b.value, fraction, path };
  });
}
