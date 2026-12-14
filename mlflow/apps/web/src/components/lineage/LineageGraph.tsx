import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { GraphEdge, GraphNode } from '@/api/entities';
import { GROUP_CLASS, groupOf } from './lineageKinds';
import { NODE_H, NODE_W, keyOf, layoutGraph } from './lineageLayout';

export interface LineageGraphProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** The item the graph is centred on, drawn with a heavier outline. */
  root?: { kind: string; id: string } | null;
  selected?: { kind: string; id: string } | null;
  onSelect: (node: GraphNode) => void;
}

const clip = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

/** Layered SVG of a lineage subgraph; every node is a button that selects it. */
export function LineageGraph({ nodes, edges, root, selected, onSelect }: LineageGraphProps) {
  const { t } = useTranslation('entities');
  const layout = useMemo(() => layoutGraph(nodes, edges), [nodes, edges]);
  const kindLabel = (k: string) => t(`kinds.${k}`, { defaultValue: k });
  const relationLabel = (r: string) => t(`relations.${r}`, { defaultValue: r });
  const rootKey = root ? keyOf(root) : null;
  const selectedKey = selected ? keyOf(selected) : null;

  return (
    <svg
      width={layout.width}
      height={layout.height}
      style={{ display: 'block' }}
      role="group"
      aria-label={t('explorer.graphAria')}
    >
      <defs>
        <marker id="lineage-arrow" markerWidth="10" markerHeight="10" refX="9" refY="5" orient="auto">
          <path d="M0,0 L10,5 L0,10 Z" className="fill-ink-400 dark:fill-ink-500" />
        </marker>
      </defs>
      {edges.map((e) => {
        const s = layout.positions.get(keyOf(e.source));
        const d = layout.positions.get(keyOf(e.target));
        if (!s || !d || keyOf(e.source) === keyOf(e.target)) return null;
        const x1 = s.x + NODE_W;
        const y1 = s.y + NODE_H / 2;
        const x2 = d.x;
        const y2 = d.y + NODE_H / 2;
        const mid = (x1 + x2) / 2;
        return (
          <g key={`${keyOf(e.source)}>${keyOf(e.target)}>${e.relation}`}>
            <path
              d={`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`}
              fill="none"
              className="stroke-ink-400 dark:stroke-ink-500"
              strokeWidth={1.4}
              markerEnd="url(#lineage-arrow)"
            />
            <text x={mid} y={(y1 + y2) / 2 - 4} fontSize="10" textAnchor="middle" className="fill-ink-500 dark:fill-ink-400">
              {clip(relationLabel(e.relation), 22)}
            </text>
          </g>
        );
      })}
      {layout.nodes.map(({ node, key, x, y }) => {
        const isRoot = key === rootKey;
        const isSelected = key === selectedKey;
        const name = node.label ?? node.id;
        return (
          <g
            key={key}
            transform={`translate(${x},${y})`}
            role="button"
            tabIndex={0}
            style={{ cursor: 'pointer' }}
            aria-pressed={isSelected}
            aria-label={t('explorer.nodeAria', { kind: kindLabel(node.kind), name })}
            onClick={() => onSelect(node)}
            onKeyDown={(ev) => {
              if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                onSelect(node);
              }
            }}
          >
            <title>{`${kindLabel(node.kind)}: ${name}`}</title>
            <rect
              width={NODE_W}
              height={NODE_H}
              rx={7}
              className={GROUP_CLASS[groupOf(node.group)]}
              fillOpacity={node.stale || node.restricted ? 0.04 : 0.1}
              strokeWidth={isRoot || isSelected ? 2.5 : 1}
              strokeDasharray={node.stale ? '4 3' : undefined}
              strokeOpacity={node.restricted ? 0.5 : 1}
            />
            <text x={10} y={17} fontSize="10" className="fill-ink-600 dark:fill-ink-400">
              {clip(kindLabel(node.kind), 28)}
            </text>
            <text x={10} y={34} fontSize="12" fontWeight="600" className="fill-ink-900 dark:fill-ink-50">
              {clip(name, 26)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
