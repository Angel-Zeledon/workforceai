/**
 * /workspaces/:wsId/lineage — Phase 4 + 12 lineage viewer.
 *
 * Renders the workspace's lineage edges as a force-directed-ish DAG
 * using plain SVG. Nodes auto-layout via a simple level walk (BFS
 * from sources). Hovering an edge reveals the relation label;
 * clicking a node refocuses the graph at that node with a depth=2
 * subgraph.
 *
 * Deliberately stays Plotly-free — the lineage edge count is tiny
 * vs. the platform's other graphs, and SVG keeps the iframe-friendly
 * footprint small.
 */

import { useParams } from 'react-router-dom';
import type { LineageEdge } from '@/api/types';
import { Govern2Lineage } from '@/components/govern2/Govern2Lineage';
import { LineageExplorer } from '@/components/lineage/LineageExplorer';

interface NodeKey {
  kind: string;
  id: string;
}

function nodeKeyStr(n: NodeKey): string {
  return `${n.kind}:${n.id}`;
}

interface LayoutedNode extends NodeKey {
  level: number;
  x: number;
  y: number;
}

// Exported for the cycle unit test.
// eslint-disable-next-line react-refresh/only-export-components
export function layoutGraph(edges: LineageEdge[]): {
  nodes: LayoutedNode[];
  positions: Map<string, { x: number; y: number }>;
} {
  // Collect nodes + their in/out degree so BFS can pick sources.
  const nodes = new Map<string, NodeKey>();
  const adj = new Map<string, string[]>();
  const inDeg = new Map<string, number>();
  for (const e of edges) {
    const s = nodeKeyStr(e.source);
    const t = nodeKeyStr(e.target);
    nodes.set(s, e.source);
    nodes.set(t, e.target);
    adj.set(s, [...(adj.get(s) ?? []), t]);
    inDeg.set(t, (inDeg.get(t) ?? 0) + 1);
    inDeg.set(s, inDeg.get(s) ?? 0);
  }
  // Levels via BFS from sources (zero in-degree).
  const level = new Map<string, number>();
  const queue: string[] = [];
  for (const [k, d] of inDeg.entries()) {
    if (d === 0) {
      level.set(k, 0);
      queue.push(k);
    }
  }
  // Fall back: if no node had inDeg=0 (cyclic), seed with the first.
  if (queue.length === 0 && nodes.size > 0) {
    const k = nodes.keys().next().value as string;
    level.set(k, 0);
    queue.push(k);
  }
  while (queue.length > 0) {
    const k = queue.shift()!;
    for (const t of adj.get(k) ?? []) {
      const newLevel = (level.get(k) ?? 0) + 1;
      // A level can never legitimately exceed nodes.size - 1; the cap makes a
      // cyclic graph terminate instead of re-queueing forever.
      if (newLevel < nodes.size && (!level.has(t) || (level.get(t) ?? 0) < newLevel)) {
        level.set(t, newLevel);
        queue.push(t);
      }
    }
  }
  // Bucket by level for x positioning.
  const buckets = new Map<number, string[]>();
  for (const [k, lvl] of level.entries()) {
    const arr = buckets.get(lvl) ?? [];
    arr.push(k);
    buckets.set(lvl, arr);
  }
  const positions = new Map<string, { x: number; y: number }>();
  const colWidth = 220;
  const rowHeight = 70;
  const maxLevel = Math.max(0, ...buckets.keys());
  for (const [lvl, ks] of buckets.entries()) {
    ks.sort();
    ks.forEach((k, i) => {
      const x = 40 + lvl * colWidth;
      const y =
        40 +
        i * rowHeight +
        (rowHeight / 2) * (1 - ks.length / (maxLevel + 1)) * 0;
      positions.set(k, { x, y });
    });
  }
  const layouted: LayoutedNode[] = [];
  for (const [k, node] of nodes.entries()) {
    const pos = positions.get(k) ?? { x: 40, y: 40 };
    layouted.push({ ...node, level: level.get(k) ?? 0, ...pos });
  }
  return { nodes: layouted, positions };
}

/** Lineage body (no page header): the graph of every kind of entity, plus column lineage and exports. */
export function LineagePanel() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  return (
    <div className="space-y-6">
      <LineageExplorer wsId={wsId} />
      <Govern2Lineage wsId={wsId} />
    </div>
  );
}
