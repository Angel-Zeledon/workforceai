/** The DAG of models: datasets and tables on the left, one column per layer, lines for every reference. */
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Workflow } from 'lucide-react';
import { transformsApi } from '@/api/transforms';
import type { DagNode } from '@/api/transforms';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorLine, codeText, statusPill, useT } from './common';

const W = 190;
const H = 46;
const GAP_X = 70;
const GAP_Y = 18;

export interface Placed extends DagNode {
  x: number;
  y: number;
}

/** Positions: column 0 holds the inputs (layer -1), then one column per layer. Pure, tested. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function layout(nodes: DagNode[]): { placed: Placed[]; width: number; height: number } {
  const cols = new Map<number, DagNode[]>();
  for (const n of nodes) {
    const c = n.layer + 1;
    cols.set(c, [...(cols.get(c) ?? []), n]);
  }
  const placed: Placed[] = [];
  let rows = 0;
  for (const [c, list] of [...cols.entries()].sort((a, b) => a[0] - b[0])) {
    list.forEach((n, i) => placed.push({ ...n, x: c * (W + GAP_X), y: i * (H + GAP_Y) }));
    rows = Math.max(rows, list.length);
  }
  const maxCol = Math.max(0, ...cols.keys());
  return { placed, width: (maxCol + 1) * (W + GAP_X) - GAP_X, height: Math.max(1, rows) * (H + GAP_Y) - GAP_Y };
}

export function DagTab({ wsId }: { wsId: string }) {
  const tt = useT();
  const q = useQuery({ queryKey: ['transforms', wsId, 'dag'], queryFn: () => transformsApi.dag(wsId) });
  const g = useMemo(() => (q.data ? layout(q.data.nodes) : null), [q.data]);
  if (q.isError) return <ErrorLine error={q.error} />;
  if (!q.data || !g) return <p className="text-[13px] text-ink-500">{tt('common.loading')}</p>;
  if (q.data.nodes.length === 0) {
    return <EmptyState icon={Workflow} title={tt('dag.emptyTitle')} description={tt('dag.emptyBody')} />;
  }
  const at = new Map(g.placed.map((n) => [n.id, n]));
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-1.5">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('dag.intro')}</p>
        <HelpTip id="transforms.dag" />
      </div>
      {q.data.problem ? <p role="alert" className="text-[13px] text-red-600">{codeText(q.data.problem)}</p> : null}
      <div className="overflow-auto rounded-lg border border-ink-200 p-4 dark:border-ink-700">
        <div className="relative" style={{ width: g.width, height: g.height }} data-testid="dag-canvas">
          <svg className="absolute inset-0" width={g.width} height={g.height} aria-hidden>
            {q.data.edges.map((e) => {
              const a = at.get(e.from);
              const b = at.get(e.to);
              if (!a || !b) return null;
              const x1 = a.x + W;
              const y1 = a.y + H / 2;
              const x2 = b.x;
              const y2 = b.y + H / 2;
              const mx = (x1 + x2) / 2;
              return <path key={`${e.from}>${e.to}`} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} fill="none" className="stroke-ink-300 dark:stroke-ink-600" strokeWidth={1.5} />;
            })}
          </svg>
          {g.placed.map((n) => (
            <div
              key={n.id}
              data-testid={`dag-node-${n.id}`}
              className={`absolute rounded-md border px-2.5 py-1.5 text-[12.5px] ${n.kind === 'model' ? 'border-accent-300 bg-accent-50 dark:border-accent-700 dark:bg-accent-900/20' : 'border-ink-200 bg-ink-50 dark:border-ink-700 dark:bg-ink-800'}`}
              style={{ left: n.x, top: n.y, width: W, height: H }}
            >
              <div className="truncate font-medium">{n.name}</div>
              <div className="flex items-center gap-1.5 text-[11px] text-ink-500">
                <span>{n.kind === 'model' ? tt(`mat.${n.materialize ?? 'table'}`) : tt(`dag.kind.${n.kind}`)}</span>
                {n.last_status ? <span className={statusPill(n.last_status)}>{tt(`modelStatus.${n.last_status}`)}</span> : null}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
