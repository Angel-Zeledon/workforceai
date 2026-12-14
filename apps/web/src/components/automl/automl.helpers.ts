/** Pure helpers of the AutoML panels (settings, compare picks, blueprint layers, frontier chart). */
import type { AutomlLimits, Blueprint, InsightRow } from '@/api/automl';
import type { AutomlMode, AutomlSettings, ImbalanceSettings, ModelSelection, TaskType } from '@/api/types';

export const MODES: AutomlMode[] = ['quick', 'autopilot', 'comprehensive', 'manual'];
export const MAX_COMPARE = 6;
export const MIN_COMPARE = 2;
export const DEFAULT_PATIENCE = 5;

/** The mode of a selection (`manual` when none is stored). */
export function modeOf(selection: ModelSelection | undefined): AutomlMode {
  return selection?.automl?.mode ?? 'manual';
}

/** A mode other than Manual picks the algorithms itself. */
export function picksAlgorithms(selection: ModelSelection | undefined): boolean {
  return modeOf(selection) !== 'manual';
}

/**
 * The selection with a new AutoML block. Manual with no budgets is stored as
 * "nothing", so pipelines that never touched it keep their saved shape.
 */
export function withAutoml(selection: ModelSelection, next: AutomlSettings): ModelSelection {
  const out: ModelSelection = { ...selection };
  const clean: AutomlSettings = { mode: next.mode };
  if (next.max_models != null) clean.max_models = next.max_models;
  if (next.max_minutes != null) clean.max_minutes = next.max_minutes;
  if (next.early_stopping) clean.early_stopping = { ...next.early_stopping };
  const empty = clean.mode === 'manual' && Object.keys(clean).length === 1;
  if (empty) delete out.automl;
  else out.automl = clean;
  return out;
}

export function withImbalance(selection: ModelSelection, next: ImbalanceSettings): ModelSelection {
  const out: ModelSelection = { ...selection };
  if (next.method === 'none') delete out.imbalance;
  else out.imbalance = { method: next.method, ...(next.ratio != null ? { ratio: next.ratio } : {}) };
  return out;
}

/** Whole number inside [min, max], or null when the box is empty / not valid. */
export function parseBudget(raw: string, min: number, max: number): number | null | 'invalid' {
  const text = raw.trim();
  if (text === '') return null;
  if (!/^\d+$/.test(text)) return 'invalid';
  const n = Number(text);
  return n < min || n > max ? 'invalid' : n;
}

/** What the account does to a budget: the value the run will really get, or null for no cap. */
export function effectiveBudget(asked: number | null | undefined, cap: number | null): number | null {
  if (cap == null) return asked ?? null;
  return asked == null || asked > cap ? cap : asked;
}

export function isCut(asked: number | null | undefined, cap: number | null): boolean {
  return cap != null && (asked == null || asked > cap);
}

/** Whether the imbalance picker applies. */
export const showsImbalance = (task: TaskType): boolean => task === 'classification';

/** Whether Autopilot / Comprehensive have a second (retrain and tune) stage for this task. */
export const hasSecondStage = (task: TaskType): boolean => task === 'classification' || task === 'regression';

export function samplePercent(limits: AutomlLimits | undefined): number {
  return Math.round((limits?.search.autopilot_sample ?? 0.32) * 100);
}

/** Add or remove a trial from the compare picks (at most six; the oldest pick stays). */
export function togglePick(picks: string[], id: string): string[] {
  if (picks.includes(id)) return picks.filter((p) => p !== id);
  return picks.length >= MAX_COMPARE ? picks : [...picks, id];
}

/**
 * Blueprint layers: nodes grouped by their longest distance from the input, so
 * parallel branches sit side by side and the chain reads top to bottom.
 */
export function layers(bp: Pick<Blueprint, 'nodes' | 'edges'>): Blueprint['nodes'][] {
  const depth = new Map<string, number>();
  const incoming = new Map<string, string[]>();
  for (const e of bp.edges) incoming.set(e.target, [...(incoming.get(e.target) ?? []), e.source]);
  const visit = (id: string, seen: Set<string>): number => {
    if (depth.has(id)) return depth.get(id)!;
    if (seen.has(id)) return 0;
    seen.add(id);
    const parents = incoming.get(id) ?? [];
    const d = parents.length === 0 ? 0 : Math.max(...parents.map((p) => visit(p, seen))) + 1;
    depth.set(id, d);
    return d;
  };
  bp.nodes.forEach((n) => visit(n.id, new Set()));
  const out: Blueprint['nodes'][] = [];
  for (const n of bp.nodes) {
    const d = depth.get(n.id) ?? 0;
    (out[d] ??= []).push(n);
  }
  return out.filter(Boolean);
}

/** A short text of a parameter value for the blueprint panel. */
export function paramText(value: unknown): string {
  if (value === null || value === undefined) return '-';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  const json = JSON.stringify(value);
  return json.length > 80 ? `${json.slice(0, 77)}...` : json;
}

/** Plotly figure: score against prediction time, the frontier highlighted. */
export function frontierFigure(
  rows: InsightRow[],
  labels: { x: string; y: string; frontier: string; others: string },
) {
  const pts = rows.filter((r) => r.cv != null && r.latency_ms_1k != null);
  const mk = (list: InsightRow[], name: string, color: string, size: number) => ({
    type: 'scatter',
    mode: 'markers',
    name,
    x: list.map((r) => r.latency_ms_1k),
    y: list.map((r) => r.cv),
    text: list.map((r) => r.name),
    hovertemplate: '%{text}<br>%{x} ms<br>%{y}<extra></extra>',
    marker: { color, size },
  });
  const front = pts.filter((r) => r.frontier_latency).sort((a, b) => (a.latency_ms_1k ?? 0) - (b.latency_ms_1k ?? 0));
  const rest = pts.filter((r) => !r.frontier_latency);
  return {
    data: [
      mk(rest, labels.others, '#94a3b8', 8),
      {
        ...mk(front, labels.frontier, '#2563eb', 11),
        mode: 'lines+markers',
        line: { color: '#2563eb', width: 1.5, dash: 'dot' },
      },
    ],
    layout: {
      xaxis: { title: { text: labels.x }, type: 'log' },
      yaxis: { title: { text: labels.y } },
      margin: { l: 56, r: 12, t: 12, b: 48 },
      legend: { orientation: 'h' },
    },
  };
}
