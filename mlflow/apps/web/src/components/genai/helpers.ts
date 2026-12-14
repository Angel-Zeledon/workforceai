/** Pure helpers of the Prompts and Traces tabs (no React). */

import type {
  MaskDetector,
  MaskRuleBody,
  OnlineHeuristic,
  OnlineKind,
  OnlineRule,
  OnlineRuleBody,
  PromptMessage,
  TraceSource,
  TraceSpan,
} from '@/api/genai';

/** Same rule as the server: a name made of letters, digits, `_` and `.` between double braces. */
const VAR_RE = /\{\{\s*([A-Za-z_][A-Za-z0-9_.]{0,63})\s*\}\}/g;

/** Variables in a template or in chat messages, in order of first use, without repeats. */
export function detectVariables(texts: readonly string[]): string[] {
  const seen: string[] = [];
  for (const text of texts) {
    for (const m of text.matchAll(VAR_RE)) {
      const name = m[1];
      if (name && !seen.includes(name)) seen.push(name);
    }
  }
  return seen;
}

/** Variables of the editor's current content. */
export function contentVariables(kind: 'text' | 'chat', template: string, messages: readonly PromptMessage[]): string[] {
  return detectVariables(kind === 'text' ? [template] : messages.map((m) => m.content));
}

/** `{{name}}` as shown in the UI (built here so i18n never interpolates it). */
export const braced = (name: string) => `{{${name}}}`;

export type SettingsParse = { ok: true; value: Record<string, unknown> | null } | { ok: false };

/** Model settings typed as JSON: blank means none; anything but an object is refused. */
export function parseSettings(text: string): SettingsParse {
  if (!text.trim()) return { ok: true, value: null };
  try {
    const v: unknown = JSON.parse(text);
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      const obj = v as Record<string, unknown>;
      return { ok: true, value: Object.keys(obj).length ? obj : null };
    }
  } catch {
    // fall through
  }
  return { ok: false };
}

/** A JSON-looking string re-indented; anything else unchanged. */
export function prettyMaybeJson(text: string | null | undefined): string {
  if (text == null) return '';
  const s = text.trim();
  if ((s.startsWith('{') && s.endsWith('}')) || (s.startsWith('[') && s.endsWith(']'))) {
    try {
      return JSON.stringify(JSON.parse(s), null, 2);
    } catch {
      return text;
    }
  }
  return text;
}

/** Any value as display text (objects as JSON). */
export function showValue(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'string') return v;
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}

export interface SpanNode {
  span: TraceSpan;
  depth: number;
}

/**
 * Spans in tree order (depth first, children by start time) with their depth.
 * A span whose parent is not in the trace is a root; cycles cannot loop.
 */
export function buildSpanTree(spans: readonly TraceSpan[]): SpanNode[] {
  const ids = new Set(spans.map((s) => s.span_id));
  const byStart = [...spans].sort((a, b) => a.offset_ms - b.offset_ms || a.span_id.localeCompare(b.span_id));
  const children = new Map<string, TraceSpan[]>();
  const roots: TraceSpan[] = [];
  for (const s of byStart) {
    const parent = s.parent_span_id;
    if (parent && parent !== s.span_id && ids.has(parent)) {
      const list = children.get(parent) ?? [];
      list.push(s);
      children.set(parent, list);
    } else {
      roots.push(s);
    }
  }
  const out: SpanNode[] = [];
  const seen = new Set<string>();
  const walk = (s: TraceSpan, depth: number) => {
    if (seen.has(s.span_id)) return;
    seen.add(s.span_id);
    out.push({ span: s, depth });
    for (const c of children.get(s.span_id) ?? []) walk(c, depth + 1);
  };
  for (const r of roots) walk(r, 0);
  // Spans only reachable through a cycle: list them at the top level.
  for (const s of byStart) if (!seen.has(s.span_id)) walk(s, 0);
  return out;
}

/** Left offset and width (percent of the trace) of a span's timeline bar. */
export function barGeometry(span: Pick<TraceSpan, 'offset_ms' | 'duration_ms'>, total: number): { left: number; width: number } {
  if (!(total > 0)) return { left: 0, width: 100 };
  const left = Math.min(100, Math.max(0, (span.offset_ms / total) * 100));
  const width = Math.max(0.5, Math.min(100 - left, (span.duration_ms / total) * 100));
  return { left, width };
}

/** Length of the whole trace on the timeline: the latest span end (or the trace duration if longer). */
export function timelineTotal(spans: readonly TraceSpan[], traceMs: number): number {
  let end = 0;
  for (const s of spans) end = Math.max(end, s.offset_ms + s.duration_ms);
  return Math.max(end, traceMs || 0);
}

export const usd = (v: number | null | undefined) =>
  v == null ? '-' : v === 0 ? '$0' : `$${v < 0.01 ? v.toFixed(4) : v.toFixed(2)}`;

export const score = (v: number | null | undefined) => (v == null ? '-' : v.toFixed(2));

/** Today as `YYYY-MM-DD` in UTC (the server's day). */
export const utcDay = (d: Date = new Date()) => d.toISOString().slice(0, 10);

/** File name of an export download. */
export function exportFilename(format: 'jsonl' | 'csv', now: Date = new Date()): string {
  const stamp = now.toISOString().slice(0, 16).replace(/[-:]/g, '').replace('T', '-');
  return `traces-${stamp}.${format}`;
}

/** Shell-safe single-quoted text. */
const sq = (s: string) => `'${s.replace(/'/g, `'"'"'`)}'`;

/** curl call that loads a prompt version by alias. */
export function loadCurl(origin: string, wsId: string, name: string, alias: string): string {
  const url = `${origin}/api/v1/workspaces/${encodeURIComponent(wsId)}/genai/prompts/by-name/${encodeURIComponent(name)}?alias=${encodeURIComponent(alias)}`;
  return `curl ${sq(url)} \\\n  -H "X-API-Key: $API_KEY"`;
}

/** Standard OpenTelemetry exporter variables for this server. */
export function otelEnv(origin: string, wsId: string, boundKey: boolean): string {
  const headers = boundKey ? 'X-API-Key=YOUR_KEY' : `X-API-Key=YOUR_KEY,X-Workspace-Id=${wsId}`;
  return [
    `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=${origin}/api/v1/tracking/otlp/v1/traces`,
    `OTEL_EXPORTER_OTLP_TRACES_HEADERS=${headers}`,
    'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf',
  ].join('\n');
}

/** What the server writes in place of a match when a rule gives no replacement. */
export const DEFAULT_REPLACEMENT: Record<MaskDetector, string> = {
  email: '[EMAIL]',
  phone: '[PHONE]',
  card: '[CARD]',
  iban: '[IBAN]',
  id_number: '[ID]',
  ip_address: '[IP]',
  regex: '[MASKED]',
};

/** Body of a rule as typed in the form; blank fields left out. */
export function maskRuleBody(f: {
  name: string;
  detector: MaskDetector;
  pattern: string;
  replacement: string;
  service: string;
  enabled: boolean;
}): MaskRuleBody {
  return {
    name: f.name.trim(),
    detector: f.detector,
    ...(f.detector === 'regex' ? { pattern: f.pattern } : {}),
    ...(f.replacement.trim() ? { replacement: f.replacement.trim() } : {}),
    service: f.service.trim() || null,
    enabled: f.enabled,
  };
}

/** Which checks need a value, and of what kind. */
export const HEURISTIC_PARAM: Record<OnlineHeuristic, 'none' | 'number' | 'text' | 'pattern'> = {
  answer_present: 'none',
  no_error: 'none',
  latency_under_ms: 'number',
  cost_under_usd: 'number',
  contains: 'text',
  not_contains: 'text',
  matches: 'pattern',
};

/** The online rule form as typed (strings, so half-typed numbers survive). */
export interface OnlineRuleForm {
  name: string;
  kind: OnlineKind;
  endpoint: string;
  rubric: string;
  heuristic: OnlineHeuristic;
  param: string;
  /** Percent of matching traces, 0-100. */
  samplePct: string;
  service: string;
  source: '' | TraceSource;
  passScore: string;
  budget: string;
  /** Blank: no alert. */
  alertBelow: string;
  minSamples: string;
  enabled: boolean;
}

export type OnlineFormError =
  | 'name'
  | 'endpoint'
  | 'rubric'
  | 'param'
  | 'sample'
  | 'pass'
  | 'budget'
  | 'alert'
  | 'minSamples';

const num = (s: string) => (s.trim() === '' ? Number.NaN : Number(s));

/** Form of an existing rule, or the defaults of a new one. */
export function onlineRuleForm(rule: OnlineRule | null, defaultBudget: number, firstEndpoint: string): OnlineRuleForm {
  return {
    name: rule?.name ?? '',
    kind: rule?.kind ?? (firstEndpoint ? 'llm' : 'heuristic'),
    endpoint: rule?.endpoint ?? firstEndpoint,
    rubric: rule?.rubric ?? '',
    heuristic: rule?.heuristic ?? 'answer_present',
    param: rule?.heuristic_param ?? '',
    samplePct: String(rule ? Math.round(rule.sample_rate * 10000) / 100 : 10),
    service: rule?.service ?? '',
    source: rule?.source ?? '',
    passScore: String(rule?.pass_score ?? 0.7),
    budget: String(rule?.daily_budget_usd || defaultBudget),
    alertBelow: rule?.alert_below == null ? '' : String(rule.alert_below),
    minSamples: String(rule?.alert_min_samples ?? 10),
    enabled: rule?.enabled ?? true,
  };
}

/** Request body of the form, or the first field that is not valid. */
export function onlineRuleBody(f: OnlineRuleForm, maxBudget: number): { body: OnlineRuleBody } | { error: OnlineFormError } {
  const name = f.name.trim();
  if (!name || name.length > 60) return { error: 'name' };
  const common = {
    name,
    kind: f.kind,
  };
  let specific: Partial<OnlineRuleBody>;
  if (f.kind === 'llm') {
    if (!f.endpoint) return { error: 'endpoint' };
    const rubric = f.rubric.trim();
    if (!rubric || rubric.length > 2000) return { error: 'rubric' };
    const budget = num(f.budget);
    if (!(budget > 0 && budget <= maxBudget)) return { error: 'budget' };
    specific = { endpoint: f.endpoint, rubric, daily_budget_usd: budget };
  } else {
    const need = HEURISTIC_PARAM[f.heuristic];
    const param = f.param.trim();
    if (need === 'number' && !(param !== '' && Number.isFinite(Number(param)) && Number(param) >= 0)) return { error: 'param' };
    if ((need === 'text' || need === 'pattern') && (param === '' || param.length > 300)) return { error: 'param' };
    specific = { heuristic: f.heuristic, heuristic_param: need === 'none' ? null : param };
  }
  const pct = num(f.samplePct);
  if (!(pct > 0 && pct <= 100)) return { error: 'sample' };
  const pass = num(f.passScore);
  if (!(pass >= 0 && pass <= 1)) return { error: 'pass' };
  let alertBelow: number | null = null;
  if (f.alertBelow.trim() !== '') {
    alertBelow = num(f.alertBelow);
    if (!(alertBelow >= 0 && alertBelow <= 1)) return { error: 'alert' };
  }
  const min = num(f.minSamples);
  if (!(Number.isInteger(min) && min >= 1 && min <= 1000)) return { error: 'minSamples' };
  return {
    body: {
      ...common,
      ...specific,
      sample_rate: Math.round(pct * 100) / 10000,
      service: f.service.trim() || null,
      source: f.source || null,
      pass_score: pass,
      alert_below: alertBelow,
      alert_min_samples: min,
      enabled: f.enabled,
    } as OnlineRuleBody,
  };
}

/** `0.25` as `25%`. */
export const percent = (v: number | null | undefined) => (v == null ? '-' : `${Math.round(v * 1000) / 10}%`);
