/**
 * Pure helpers of the DAG editor: layout, edits and the local (YAML-free) checks.
 * The server validates again on every write; these checks only give instant
 * feedback and use the same error codes (`pipeline_*`).
 */
import type {
  PipelineDefinition,
  PipelineStep,
  StepStatus,
  ValidationIssue,
} from '@/api/orchestrationTypes';

export const NODE_W = 176;
export const NODE_H = 56;
export const GAP_X = 64;
export const GAP_Y = 24;
export const PAD = 16;

export const STEP_ID_RE = /^[a-z][a-z0-9_]{0,39}$/;

export interface LayoutNode {
  id: string;
  layer: number;
  row: number;
  x: number;
  y: number;
}

export interface LayoutEdge {
  from: string;
  to: string;
}

export interface Layout {
  nodes: LayoutNode[];
  edges: LayoutEdge[];
  layers: string[][];
  width: number;
  height: number;
}

/** Layer of a step = length of the longest chain of `needs` before it (a cycle falls back to layer 0). */
export function layerOf(steps: readonly PipelineStep[]): Map<string, number> {
  const byId = new Map(steps.map((s) => [s.id, s]));
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    const cached = memo.get(id);
    if (cached !== undefined) return cached;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let d = 0;
    for (const n of byId.get(id)?.needs ?? []) {
      if (byId.has(n)) d = Math.max(d, depth(n) + 1);
    }
    visiting.delete(id);
    memo.set(id, d);
    return d;
  };
  for (const s of steps) depth(s.id);
  return memo;
}

export function layoutLayers(steps: readonly PipelineStep[]): Layout {
  const layerMap = layerOf(steps);
  const maxLayer = steps.reduce((m, s) => Math.max(m, layerMap.get(s.id) ?? 0), -1);
  const layers: string[][] = Array.from({ length: maxLayer + 1 }, () => []);
  for (const s of steps) layers[layerMap.get(s.id) ?? 0].push(s.id);
  const nodes: LayoutNode[] = [];
  layers.forEach((ids, layer) => {
    ids.forEach((id, row) => {
      nodes.push({
        id,
        layer,
        row,
        x: PAD + layer * (NODE_W + GAP_X),
        y: PAD + row * (NODE_H + GAP_Y),
      });
    });
  });
  const known = new Set(steps.map((s) => s.id));
  const edges: LayoutEdge[] = [];
  for (const s of steps) for (const n of s.needs) if (known.has(n)) edges.push({ from: n, to: s.id });
  const rows = layers.reduce((m, l) => Math.max(m, l.length), 0);
  return {
    nodes,
    edges,
    layers,
    width: PAD * 2 + Math.max(layers.length, 1) * NODE_W + Math.max(layers.length - 1, 0) * GAP_X,
    height: PAD * 2 + Math.max(rows, 1) * NODE_H + Math.max(rows - 1, 0) * GAP_Y,
  };
}

// ----------------------------------------------------------------- graph model

export interface GraphNode {
  id: string;
  type: string;
  name: string;
}
export interface Graph {
  nodes: GraphNode[];
  edges: LayoutEdge[];
}

export function specToGraph(spec: Pick<PipelineDefinition, 'steps'>): Graph {
  return {
    nodes: spec.steps.map((s) => ({ id: s.id, type: s.type, name: s.name || s.id })),
    edges: layoutLayers(spec.steps).edges,
  };
}

/** Writes a graph's edges back into the steps' `needs` (keeps every other step field). */
export function graphToSpec(spec: PipelineDefinition, graph: Graph): PipelineDefinition {
  const needs = new Map<string, string[]>();
  for (const e of graph.edges) needs.set(e.to, [...(needs.get(e.to) ?? []), e.from]);
  const kept = new Set(graph.nodes.map((n) => n.id));
  const steps = spec.steps
    .filter((s) => kept.has(s.id))
    .map((s) => ({ ...s, needs: [...new Set(needs.get(s.id) ?? [])] }));
  return { ...spec, steps };
}

export function emptySpec(name = ''): PipelineDefinition {
  return { name, description: '', params: {}, steps: [] };
}

/** A free id like `train`, `train_2`, ... */
export function uniqueStepId(steps: readonly PipelineStep[], base: string): string {
  const root = base.replace(/[^a-z0-9_]/g, '_').replace(/^[^a-z]+/, '') || 'step';
  const taken = new Set(steps.map((s) => s.id));
  if (!taken.has(root)) return root;
  for (let i = 2; i < 1000; i++) {
    const id = `${root}_${i}`.slice(0, 40);
    if (!taken.has(id)) return id;
  }
  return `${root}_x`;
}

export function addStep(
  spec: PipelineDefinition,
  type: string,
  opts: { id?: string; needs?: string[]; params?: Record<string, unknown> } = {},
): PipelineDefinition {
  const id = uniqueStepId(spec.steps, opts.id ?? type);
  const step: PipelineStep = { id, type, needs: opts.needs ?? [], params: opts.params ?? {} };
  return { ...spec, steps: [...spec.steps, step] };
}

export function removeStep(spec: PipelineDefinition, id: string): PipelineDefinition {
  return {
    ...spec,
    steps: spec.steps.filter((s) => s.id !== id).map((s) => ({ ...s, needs: s.needs.filter((n) => n !== id) })),
  };
}

export function updateStep(spec: PipelineDefinition, id: string, patch: Partial<PipelineStep>): PipelineDefinition {
  const renamed = patch.id !== undefined && patch.id !== id;
  return {
    ...spec,
    steps: spec.steps.map((s) => {
      if (s.id === id) return { ...s, ...patch };
      return renamed ? { ...s, needs: s.needs.map((n) => (n === id ? (patch.id as string) : n)) } : s;
    }),
  };
}

/** True when adding `from -> to` would close a cycle (or is a self loop). */
export function wouldCycle(steps: readonly PipelineStep[], from: string, to: string): boolean {
  if (from === to) return true;
  // A cycle appears when `from` is already reachable from `to` through dependants.
  const children = new Map<string, string[]>();
  for (const s of steps) for (const n of s.needs) children.set(n, [...(children.get(n) ?? []), s.id]);
  const seen = new Set<string>();
  const stack = [to];
  while (stack.length) {
    const cur = stack.pop() as string;
    if (cur === from) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    stack.push(...(children.get(cur) ?? []));
  }
  return false;
}

export function connect(spec: PipelineDefinition, from: string, to: string): PipelineDefinition {
  if (wouldCycle(spec.steps, from, to)) return spec;
  return updateStep(spec, to, {
    needs: [...new Set([...(spec.steps.find((s) => s.id === to)?.needs ?? []), from])],
  });
}

export function disconnect(spec: PipelineDefinition, from: string, to: string): PipelineDefinition {
  return updateStep(spec, to, { needs: (spec.steps.find((s) => s.id === to)?.needs ?? []).filter((n) => n !== from) });
}

// ------------------------------------------------------------- local validation

/** Instant checks (duplicates, unknown needs, cycles, step cap); the server is the authority. */
export function validateLocal(
  spec: PipelineDefinition,
  opts: { knownTypes?: readonly string[]; maxSteps?: number | null } = {},
): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  const seen = new Set<string>();
  const ids = new Set(spec.steps.map((s) => s.id));
  for (const s of spec.steps) {
    if (!STEP_ID_RE.test(s.id)) issues.push({ code: 'pipeline_invalid_spec', step_id: s.id, params: { detail: 'id' } });
    if (seen.has(s.id)) issues.push({ code: 'pipeline_duplicate_step', step_id: s.id, params: { step_id: s.id } });
    seen.add(s.id);
    if (opts.knownTypes && !opts.knownTypes.includes(s.type)) {
      issues.push({ code: 'pipeline_unknown_step_type', step_id: s.id, params: { step_id: s.id, type: s.type } });
    }
    for (const n of s.needs) {
      if (!ids.has(n)) issues.push({ code: 'pipeline_unknown_need', step_id: s.id, params: { step_id: s.id, name: n } });
    }
  }
  if (opts.maxSteps != null && spec.steps.length > opts.maxSteps) {
    issues.push({ code: 'pipeline_too_many_steps', params: { limit: opts.maxSteps } });
  }
  if (hasCycle(spec.steps)) issues.push({ code: 'pipeline_cycle' });
  return issues;
}

export function hasCycle(steps: readonly PipelineStep[]): boolean {
  const indeg = new Map<string, number>();
  const children = new Map<string, string[]>();
  const ids = new Set(steps.map((s) => s.id));
  for (const s of steps) indeg.set(s.id, 0);
  for (const s of steps) {
    for (const n of new Set(s.needs)) {
      if (!ids.has(n)) continue;
      indeg.set(s.id, (indeg.get(s.id) ?? 0) + 1);
      children.set(n, [...(children.get(n) ?? []), s.id]);
    }
  }
  const queue = [...indeg.entries()].filter(([, d]) => d === 0).map(([id]) => id);
  let done = 0;
  while (queue.length) {
    const id = queue.shift() as string;
    done++;
    for (const c of children.get(id) ?? []) {
      indeg.set(c, (indeg.get(c) ?? 0) - 1);
      if (indeg.get(c) === 0) queue.push(c);
    }
  }
  return done < steps.length;
}

// --------------------------------------------------------------------- status

export type NodeTone = 'success' | 'warn' | 'danger' | 'accent' | 'neutral';

export function statusTone(status: StepStatus | undefined): NodeTone {
  switch (status) {
    case 'succeeded':
    case 'cached':
    case 'reused':
      return 'success';
    case 'failed':
      return 'danger';
    case 'running':
      return 'accent';
    case 'waiting':
      return 'warn';
    default:
      return 'neutral';
  }
}

/** Fan-out instances (`train[0]`, `train[1]`) fold into one status for their base step. */
export function foldStatus(statuses: readonly StepStatus[]): StepStatus | undefined {
  if (!statuses.length) return undefined;
  const order: StepStatus[] = ['failed', 'running', 'waiting', 'pending', 'cancelled', 'succeeded', 'cached', 'reused', 'skipped'];
  for (const o of order) if (statuses.includes(o)) return o;
  return statuses[0];
}

/** A step's params field as text (strings stay as typed, everything else JSON). */
export function paramText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value === undefined) return '';
  return JSON.stringify(value);
}

/** Inverse of `paramText` for a typed field: numbers/booleans/JSON are parsed, else the string stays. */
export function parseParam(text: string, type: string): unknown {
  const t = text.trim();
  if (t === '') return undefined;
  if (t.startsWith('{{')) return text;
  if (type === 'number') {
    const n = Number(t);
    return Number.isFinite(n) ? n : text;
  }
  if (type === 'boolean') return t === 'true' ? true : t === 'false' ? false : text;
  if (type === 'list' || type === 'object') {
    try {
      return JSON.parse(t);
    } catch {
      return text;
    }
  }
  return text;
}
