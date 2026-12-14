/** Layered layout of a lineage subgraph: sources on the left, what depends on them to the right. */
import type { GraphEdge, GraphNode } from '@/api/entities';

export interface Placed {
  node: GraphNode;
  key: string;
  level: number;
  x: number;
  y: number;
}

export interface Layout {
  nodes: Placed[];
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
}

export const NODE_W = 190;
export const NODE_H = 44;
const COL = 250;
const ROW = 62;
const PAD = 24;

export const keyOf = (n: { kind: string; id: string }) => `${n.kind}:${n.id}`;

/**
 * Level = longest path from a source, capped so a cycle terminates. Nodes of a level are stacked in
 * the order of their neighbours' rows (one barycenter pass) so edges cross less.
 */
export function layoutGraph(nodes: GraphNode[], edges: GraphEdge[]): Layout {
  const byKey = new Map(nodes.map((n) => [keyOf(n), n]));
  const out = new Map<string, string[]>();
  const incoming = new Map<string, string[]>();
  const indeg = new Map<string, number>();
  for (const k of byKey.keys()) indeg.set(k, 0);
  for (const e of edges) {
    const s = keyOf(e.source);
    const t = keyOf(e.target);
    if (!byKey.has(s) || !byKey.has(t) || s === t) continue;
    out.set(s, [...(out.get(s) ?? []), t]);
    incoming.set(t, [...(incoming.get(t) ?? []), s]);
    indeg.set(t, (indeg.get(t) ?? 0) + 1);
  }
  const level = new Map<string, number>();
  const queue: string[] = [];
  for (const [k, d] of indeg) {
    if (d === 0) {
      level.set(k, 0);
      queue.push(k);
    }
  }
  if (queue.length === 0 && byKey.size > 0) {
    const first = byKey.keys().next().value as string;
    level.set(first, 0);
    queue.push(first);
  }
  const cap = byKey.size;
  while (queue.length > 0) {
    const k = queue.shift()!;
    for (const t of out.get(k) ?? []) {
      const next = (level.get(k) ?? 0) + 1;
      if (next < cap && (level.get(t) ?? -1) < next) {
        level.set(t, next);
        queue.push(t);
      }
    }
  }
  for (const k of byKey.keys()) if (!level.has(k)) level.set(k, 0);

  const columns = new Map<number, string[]>();
  for (const [k, l] of level) columns.set(l, [...(columns.get(l) ?? []), k]);
  const rowOf = new Map<string, number>();
  const maxLevel = Math.max(0, ...columns.keys());
  for (let l = 0; l <= maxLevel; l++) {
    const keys = columns.get(l) ?? [];
    const bary = (k: string) => {
      const ps = (incoming.get(k) ?? []).map((p) => rowOf.get(p)).filter((v): v is number => v !== undefined);
      return ps.length ? ps.reduce((a, b) => a + b, 0) / ps.length : Number.MAX_SAFE_INTEGER;
    };
    keys.sort((a, b) => bary(a) - bary(b) || (byKey.get(a)!.label ?? '').localeCompare(byKey.get(b)!.label ?? '') || a.localeCompare(b));
    keys.forEach((k, i) => rowOf.set(k, i));
  }
  const positions = new Map<string, { x: number; y: number }>();
  const placed: Placed[] = [];
  let height = 0;
  for (const [k, l] of level) {
    const x = PAD + l * COL;
    const y = PAD + (rowOf.get(k) ?? 0) * ROW;
    positions.set(k, { x, y });
    placed.push({ node: byKey.get(k)!, key: k, level: l, x, y });
    height = Math.max(height, y + NODE_H + PAD);
  }
  placed.sort((a, b) => a.level - b.level || a.y - b.y);
  return { nodes: placed, positions, width: PAD * 2 + maxLevel * COL + NODE_W, height: Math.max(height, 120) };
}
