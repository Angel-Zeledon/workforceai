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

import { ArrowLeft } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { lineageApi } from '@/api/endpoints';
import { datavalApi } from '@/api/dataval';
import { Button } from '@/components/ui/Button';
import type { LineageEdge } from '@/api/types';
import { Govern2Lineage } from '@/components/govern2/Govern2Lineage';
import { Pagination } from '@/components/ui/Pagination';
import { WithHelp } from '@/components/ui/HelpTip';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatInteger } from '@/i18n/format';

// Categorical node colours as Tailwind fill/stroke utilities (full class
// strings so the JIT picks them up). The node fill is drawn at 10% opacity
// so the mid-tone strokes read on both light and dark surfaces.
const KIND_CLASS: Record<string, string> = {
  data_source: 'fill-accent-500 stroke-accent-500',
  dataset: 'fill-sky-500 stroke-sky-500',
  experiment: 'fill-purple-500 stroke-purple-500',
  trial: 'fill-pink-500 stroke-pink-500',
  run: 'fill-warn-500 stroke-warn-500',
  registered_model: 'fill-success-500 stroke-success-500',
  registered_model_version: 'fill-success-600 stroke-success-600',
  deployment: 'fill-danger-500 stroke-danger-500',
  analysis: 'fill-indigo-500 stroke-indigo-500',
};
const KIND_CLASS_FALLBACK = 'fill-ink-500 stroke-ink-500';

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

/** Lineage graph body (no page header): the Models > Lineage tab. */
export function LineagePanel() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('automation');
  const [focusNode, setFocusNode] = useState<NodeKey | null>(null);
  const [edgesPageRaw, setEdgesPage] = useState(0);
  // Unknown kinds/relations (a newer server) fall back to the raw identifier.
  const kindLabel = (k: string) => t(`lineage.kinds.${k}`, { defaultValue: k });
  const relationLabel = (r: string) => t(`lineage.relations.${r}`, { defaultValue: r });

  const graph = useQuery({
    queryKey: [
      'lineage',
      wsId,
      focusNode ? `${focusNode.kind}:${focusNode.id}` : 'all',
    ],
    queryFn: () =>
      lineageApi.forWorkspace(
        wsId,
        focusNode
          ? { node_kind: focusNode.kind, node_id: focusNode.id, depth: 2 }
          : undefined,
      ),
    enabled: !!wsId,
  });

  const impact = useQuery({
    queryKey: ['lineage-impact', wsId, focusNode ? `${focusNode.kind}:${focusNode.id}` : 'none'],
    queryFn: () => datavalApi.impact(wsId, focusNode!.kind, focusNode!.id),
    enabled: !!wsId && !!focusNode,
    retry: false,
  });

  const { nodes, positions } = useMemo(
    () => layoutGraph(graph.data?.edges ?? []),
    [graph.data],
  );

  const width = Math.max(
    600,
    ...nodes.map((n) => n.x + 200),
  );
  const height = Math.max(
    400,
    ...nodes.map((n) => n.y + 80),
  );

  const edgesPage = clampPage(edgesPageRaw, graph.data?.edges?.length ?? 0);

  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-500">
        <WithHelp id="data.lineage">
          {focusNode
            ? t('lineage.subtitleFocus', { node: `${kindLabel(focusNode.kind)} ${focusNode.id.slice(0, 8)}` })
            : t('lineage.subtitleAll')}
        </WithHelp>
      </p>

      {focusNode && (
        <button
          type="button"
          className="btn-secondary text-xs"
          onClick={() => setFocusNode(null)}
        >
          <ArrowLeft className="mr-1 inline h-3.5 w-3.5" aria-hidden />
          {t('lineage.clearFocus')}
        </button>
      )}

      {focusNode && impact.data && (
        <section className="card space-y-2" aria-label={t('lineage.impact.title')}>
          <h2 className="h-section">
            <WithHelp id="data.lineageImpact">{t('lineage.impact.title')}</WithHelp>
          </h2>
          <p className="text-sm text-ink-600 dark:text-ink-300">
            {t('lineage.impact.summary', {
              runs: impact.data.summary.runs,
              models: impact.data.summary.models,
              deployments: impact.data.summary.deployments,
              live: impact.data.summary.live_deployments,
            })}
          </p>
          {Object.entries(impact.data.affected)
            .filter(([k]) => k === 'registered_model_version' || k === 'deployment')
            .map(([k, items]) => (
              <div key={k} className="text-xs">
                <span className="font-medium">{kindLabel(k)}: </span>
                {items.slice(0, 12).map((n) => n.label).join(', ')}
                {items.length > 12 ? ` +${items.length - 12}` : ''}
              </div>
            ))}
          {impact.data.summary.runs + impact.data.summary.deployments === 0 && (
            <p className="text-xs text-ink-500">{t('lineage.impact.none')}</p>
          )}
        </section>
      )}

      {graph.isError && (
        <div className="card space-y-3" role="alert">
          <p className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(graph.error)}</p>
          <Button onClick={() => void graph.refetch()}>
            {t('actions.retry', { ns: 'common' })}
          </Button>
        </div>
      )}

      {graph.isLoading && (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      )}

      {graph.data && (graph.data.edges?.length ?? 0) === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
          <h2 className="text-base font-semibold">{t('lineage.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">
            {t('lineage.emptyBody')}
          </p>
        </div>
      )}

      {graph.data && (graph.data.edges?.length ?? 0) > 0 && (
        <div className="card max-h-[60vh] overflow-auto p-0">
          <svg
            width={width}
            height={height}
            style={{ display: 'block' }}
            role="img"
            aria-label={t('lineage.graphAria')}
          >
            <defs>
              <marker
                id="arrow"
                markerWidth="10"
                markerHeight="10"
                refX="10"
                refY="5"
                orient="auto"
              >
                <path d="M0,0 L10,5 L0,10 Z" className="fill-ink-400 dark:fill-ink-500" />
              </marker>
            </defs>
            {graph.data.edges.map((e) => {
              const s = positions.get(nodeKeyStr(e.source));
              const t = positions.get(nodeKeyStr(e.target));
              if (!s || !t) return null;
              return (
                <g key={e.id}>
                  <line
                    x1={s.x + 80}
                    y1={s.y + 20}
                    x2={t.x}
                    y2={t.y + 20}
                    className="stroke-ink-400 dark:stroke-ink-500"
                    strokeWidth={1.5}
                    markerEnd="url(#arrow)"
                  />
                  <text
                    x={(s.x + 80 + t.x) / 2}
                    y={(s.y + t.y) / 2 + 15}
                    fontSize="10"
                    className="fill-ink-500 dark:fill-ink-400"
                    textAnchor="middle"
                  >
                    {relationLabel(e.relation)}
                  </text>
                </g>
              );
            })}
            {nodes.map((n) => (
              <g
                key={nodeKeyStr(n)}
                transform={`translate(${n.x},${n.y})`}
                style={{ cursor: 'pointer' }}
                role="button"
                tabIndex={0}
                aria-label={t('lineage.nodeAria', { kind: kindLabel(n.kind), id: n.id.slice(0, 8) })}
                onClick={() => setFocusNode({ kind: n.kind, id: n.id })}
                onKeyDown={(ev) => {
                  if (ev.key === 'Enter' || ev.key === ' ') {
                    ev.preventDefault();
                    setFocusNode({ kind: n.kind, id: n.id });
                  }
                }}
              >
                <rect
                  x={0}
                  y={0}
                  width={170}
                  height={40}
                  rx={6}
                  className={KIND_CLASS[n.kind] ?? KIND_CLASS_FALLBACK}
                  fillOpacity={0.1}
                />
                <text x={10} y={16} fontSize="10" className="fill-ink-600 dark:fill-ink-400">
                  {kindLabel(n.kind)}
                </text>
                <text
                  x={10}
                  y={30}
                  fontSize="12"
                  fontWeight="600"
                  className="fill-ink-900 dark:fill-ink-50"
                >
                  {n.id.slice(0, 8)}…
                </text>
              </g>
            ))}
          </svg>
        </div>
      )}

      {graph.data && (graph.data.edges?.length ?? 0) > 0 && (
        <section>
          <h2 className="h-section mb-2">
            {t('lineage.edgesTitle', { total: formatInteger(graph.data.edges.length) })}
          </h2>
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-3 py-1.5 text-left font-medium">{t('lineage.columns.source')}</th>
                  <th className="px-3 py-1.5 text-left font-medium">{t('lineage.columns.relation')}</th>
                  <th className="px-3 py-1.5 text-left font-medium">{t('lineage.columns.target')}</th>
                  <th className="px-3 py-1.5 text-left font-medium">{t('lineage.columns.when')}</th>
                </tr>
              </thead>
              <tbody>
                {paginate(graph.data.edges, edgesPage).map((e) => (
                  <tr
                    key={e.id}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-3 py-1.5">
                      <code className="text-xs">
                        {kindLabel(e.source.kind)} {e.source.id.slice(0, 8)}…
                      </code>
                    </td>
                    <td className="px-3 py-1.5">
                      <span className="pill-neutral">{relationLabel(e.relation)}</span>
                    </td>
                    <td className="px-3 py-1.5">
                      <code className="text-xs">
                        {kindLabel(e.target.kind)} {e.target.id.slice(0, 8)}…
                      </code>
                    </td>
                    <td className="px-3 py-1.5 text-ink-500">
                      {formatDateTime(e.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
          <Pagination
            page={edgesPage}
            total={graph.data.edges.length}
            onPage={setEdgesPage}
            className="mt-3"
          />
        </section>
      )}
      <Govern2Lineage wsId={wsId} />
    </div>
  );
}
