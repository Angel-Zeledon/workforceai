/** Pure helpers of the report editor: new blocks, defaults once data is known, ordering. */
import type { CompareData, ReportBlock, ReportBlockType } from '@/api/trackingReports';
import { MAX_COMPARE_RUNS } from '@/api/trackingReports';
import { buildAxes, defaultParallelColumns, isSystemKey } from '@/components/tracking/compare/compareData';

export function newBlock(type: ReportBlockType, runIds: string[] = []): ReportBlock {
  switch (type) {
    case 'markdown':
      return { type, text: '' };
    case 'chart':
      return { type, run_ids: runIds, metric: '', x: 'step', smoothing: 0, log_y: false };
    case 'table':
      return { type, run_ids: runIds, columns: [] };
    case 'params_diff':
      return { type, run_ids: runIds };
    case 'scatter':
      return { type, run_ids: runIds, x: '', y: '' };
    case 'parallel':
      return { type, run_ids: runIds, columns: [] };
  }
}

/** Fill the fields a block leaves empty (metric, axes, columns) from the loaded data; same object when nothing changes. */
export function withDefaults(block: ReportBlock, d: CompareData): ReportBlock {
  switch (block.type) {
    case 'chart': {
      if (block.metric) return block;
      const first = Object.keys(d.series).find((k) => !isSystemKey(k));
      return first ? { ...block, metric: first } : block;
    }
    case 'table':
    case 'parallel': {
      if (block.columns.length > 0) return block;
      const cols = defaultParallelColumns(d);
      return cols.length ? { ...block, columns: cols } : block;
    }
    case 'scatter': {
      if (block.x && block.y) return block;
      const axes = buildAxes(d);
      if (axes.length === 0) return block;
      const x = block.x || (d.params.find((p) => p.differs) ? `params.${d.params.find((p) => p.differs)!.key}` : axes[0]!.id);
      const y = block.y || axes.find((a) => a.kind === 'metric')?.id || axes[axes.length - 1]!.id;
      return { ...block, x, y };
    }
    default:
      return block;
  }
}

export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  if (to < 0 || to >= items.length || from === to) return [...items];
  const out = [...items];
  const [it] = out.splice(from, 1);
  out.splice(to, 0, it!);
  return out;
}

export const blockRunIds = (b: ReportBlock): string[] => (b.type === 'markdown' ? [] : b.run_ids);

export const clampRuns = (ids: readonly string[]) => ids.slice(0, MAX_COMPARE_RUNS);

/** File-name friendly form of a title. */
export function slugify(s: string): string {
  return (
    s
      .toLowerCase()
      .normalize('NFKD')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 60) || 'report'
  );
}
