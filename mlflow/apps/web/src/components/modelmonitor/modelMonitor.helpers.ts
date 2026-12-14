import type {
  CatalogEntry,
  Granularity,
  MonitorChannel,
  MonitorChannelKind,
  MonitorConfig,
  MonitorFamily,
  MonitorRule,
  MonitorWindow,
} from '@/api/modelMonitor';
import { formatDate, formatDateTime } from '@/i18n/format';

/** Families drawn on the dashboard, in order. `volume` has no card of its own. */
export const DASHBOARD_FAMILIES = [
  'prediction_drift',
  'quality',
  'input_drift',
  'performance',
  'attribution_drift',
  'text_drift',
  'embedding_drift',
  'custom',
] as const satisfies readonly MonitorFamily[];
export type DashboardFamily = (typeof DASHBOARD_FAMILIES)[number];

export const GRANULARITIES: Granularity[] = ['hour', 'day', 'week'];

export const DEFAULT_LOOKBACK: Record<Granularity, number> = { hour: 48, day: 30, week: 12 };

/** Metrics whose natural range is 0..1 (rates, scores, shares). */
const UNIT_RANGE = new Set([
  'error_rate',
  'positive_rate',
  'dq_missing_rate',
  'dq_out_of_range_rate',
  'dq_new_category_rate',
  'dq_schema_violation_rate',
  'label_coverage',
  'accuracy',
  'precision',
  'recall',
  'f1',
  'auc',
  'attribution_ndcg',
  'text_token_js',
  'text_oov_rate',
]);

/** Most text / embedding columns the server watches of each kind. */
export const MAX_EMBED_COLUMNS = 5;

export function isUnitRange(metric: string): boolean {
  return UNIT_RANGE.has(metric);
}

/** The metric keys each family chart plots, given the model's task and what the windows carry. */
export function familySeries(
  family: DashboardFamily,
  task: string | null,
  windows: MonitorWindow[],
  customNames: string[],
): string[] {
  const has = (k: string) => windows.some((w) => typeof w.metrics[k] === 'number');
  switch (family) {
    case 'prediction_drift': {
      const keys = ['prediction_psi', 'prediction_js', 'score_psi'].filter(has);
      const level = task === 'regression' ? 'prediction_mean' : 'positive_rate';
      return has(level) ? [...keys, level] : keys;
    }
    case 'quality':
      return ['dq_missing_rate', 'dq_out_of_range_rate', 'dq_new_category_rate', 'dq_schema_violation_rate', 'error_rate'].filter(has);
    case 'input_drift':
      return ['feature_psi_max'].filter(has);
    case 'performance': {
      const cls = ['accuracy', 'precision', 'recall', 'f1', 'auc', 'log_loss'];
      const reg = ['mae', 'rmse', 'mape', 'r2', 'bias'];
      return [...(task === 'regression' ? reg : cls), 'label_coverage'].filter(has);
    }
    case 'attribution_drift':
      return ['attribution_ndcg', 'attribution_shift_max'].filter(has);
    case 'text_drift':
      return ['text_length_psi', 'text_token_js', 'text_oov_rate'].filter(has);
    case 'embedding_drift':
      return ['embedding_centroid_distance', 'embedding_mmd'].filter(has);
    case 'custom':
      return customNames.map((n) => `custom:${n}`).filter(has);
  }
}

/** Metrics that sit on very different scales are drawn in separate charts. */
export function splitByScale(keys: string[]): string[][] {
  const unit = keys.filter((k) => isUnitRange(k));
  const other = keys.filter((k) => !isUnitRange(k));
  return [unit, other].filter((g) => g.length > 0);
}

export function windowLabel(w: MonitorWindow, granularity: Granularity): string {
  return granularity === 'hour' ? formatDateTime(w.window_start) : formatDate(w.window_start);
}

export function metricLabelKey(metric: string): string {
  return metric.startsWith('custom:') ? 'custom' : metric;
}

/** Group the catalogue by family, keeping the server's order. */
export function groupCatalog(catalog: CatalogEntry[]): Map<MonitorFamily, CatalogEntry[]> {
  const out = new Map<MonitorFamily, CatalogEntry[]>();
  for (const c of catalog) out.set(c.family, [...(out.get(c.family) ?? []), c]);
  return out;
}

/** Channel config the API expects, or null when the field is empty or malformed. */
export function channelFromInput(kind: MonitorChannelKind, raw: string): MonitorChannel | null {
  const value = raw.trim();
  if (!value) return null;
  if (kind === 'email') {
    const to = value
      .split(/[\s,;]+/)
      .map((v) => v.trim())
      .filter(Boolean);
    const ok = to.length > 0 && to.every((a) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(a));
    return ok ? { kind, config: { to } } : null;
  }
  try {
    const u = new URL(value);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  } catch {
    return null;
  }
  return { kind, config: kind === 'slack' ? { webhook_url: value } : { url: value } };
}

/** The text a person typed for a stored channel. */
export function channelToInput(ch: MonitorChannel): string {
  const c = ch.config;
  if (ch.kind === 'email') return Array.isArray(c.to) ? c.to.join(', ') : '';
  const v = ch.kind === 'slack' ? c.webhook_url : c.url;
  return typeof v === 'string' ? v : '';
}

export function newRule(metric: string): MonitorRule {
  return {
    name: '',
    metric,
    comparator: 'gt',
    threshold: 0.2,
    recovery_threshold: null,
    breach_windows: 2,
    clear_windows: 2,
    channels: [],
    retrain: false,
    enabled: true,
  };
}

/** The settings body: only keys the server knows (it refuses the others). */
export function toBody(c: MonitorConfig): MonitorConfig {
  return {
    enabled: c.enabled,
    granularity: c.granularity,
    lookback_windows: c.lookback_windows,
    baseline: c.baseline.kind === 'reference_window' ? { kind: 'reference_window', start: c.baseline.start, end: c.baseline.end } : { kind: 'training' },
    label_delay_hours: c.label_delay_hours,
    min_labelled: c.min_labelled,
    min_rows: c.min_rows,
    segments: c.segments,
    text_columns: c.text_columns ?? [],
    embedding_columns: c.embedding_columns ?? [],
    custom_metrics: c.custom_metrics.map((m) => ({ name: m.name, formula: m.formula })),
    rules: c.rules,
    explain_sample_rate: c.explain_sample_rate,
    explain_max_per_day: c.explain_max_per_day,
  };
}

export function sameConfig(a: MonitorConfig, b: MonitorConfig): boolean {
  return JSON.stringify(toBody(a)) === JSON.stringify(toBody(b));
}

/** `datetime-local` input value of an ISO time (local time, minutes). */
export function toLocalInput(iso: string | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function fromLocalInput(v: string): string {
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? '' : d.toISOString();
}

/** The real-answers call, as a copyable HTTP request (no client library needed). */
export function groundTruthSnippet(url: string): string {
  const body = {
    items: [
      { prediction_id: '<request_id>:0', value: 'yes' },
      { prediction_id: 'order-1042', value: 'no', observed_at: '2026-01-31T10:00:00Z' },
    ],
  };
  return [
    `curl -X POST '${url}' \\`,
    `  -H 'X-API-Key: YOUR_API_KEY' \\`,
    `  -H 'Content-Type: application/json' \\`,
    `  -d '${JSON.stringify(body, null, 2)}'`,
  ].join('\n');
}

/** Predict URL of a deployment -> its ground-truth URL. */
export function groundTruthUrl(predictUrl: string | undefined, deploymentId: string): string {
  const path = `/deployments/${encodeURIComponent(deploymentId)}/ground-truth`;
  if (predictUrl) {
    const m = predictUrl.match(/^(.*)\/deployments\/[^/]+\/predict\/?$/);
    if (m) return `${m[1]}${path}`;
  }
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  return `${origin}/api/v1${path}`;
}
