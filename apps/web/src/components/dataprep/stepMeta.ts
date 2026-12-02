import type { ComponentType } from 'react';
import {
  Blend,
  Boxes,
  ChevronsUpDown,
  Columns3,
  Copy,
  FlaskConical,
  Hash,
  Layers,
  ListTree,
  Pencil,
  SlidersHorizontal,
  Table2,
} from 'lucide-react';
import type { Condition, KeyPair, PrepOp, PrepStep } from '@/api/dataprep';
import { valueText } from './recipe.helpers';
import type { Tt } from './tt';

export const OP_ICONS: Record<PrepOp, ComponentType<{ className?: string }>> = {
  join: Blend,
  union: Layers,
  filter: SlidersHorizontal,
  select: Columns3,
  rename: Pencil,
  group_by: Boxes,
  pivot: Table2,
  unpivot: ListTree,
  compute: Hash,
  sort: ChevronsUpDown,
  dedupe: Copy,
  sample: FlaskConical,
};

function list(v: unknown): string {
  return Array.isArray(v) ? v.join(', ') : String(v ?? '');
}

/** One line that says what the step does. */
export function stepSummary(s: PrepStep, tt: Tt): string {
  switch (s.op) {
    case 'join': {
      const keys = ((s.keys ?? []) as KeyPair[]).filter((k) => k.left && k.right);
      const on = s.as_of
        ? `${s.as_of.left} ~ ${s.as_of.right}`
        : keys.map((k) => (k.left === k.right ? k.left : `${k.left} = ${k.right}`)).join(', ');
      return tt('prepare.sum.join', { how: tt(`prepare.join.how_${s.how ?? 'left'}`).toLowerCase(), with: s.with || '?', on: on || '?' });
    }
    case 'union':
      return tt('prepare.sum.union', { with: s.with || '?' });
    case 'filter': {
      const c = (s.conditions ?? []) as Condition[];
      if (c.length === 0) return tt('prepare.sum.filterNone');
      const first = `${c[0]!.column || '?'} ${tt(`prepare.filter.op_${c[0]!.operator}`).toLowerCase()} ${valueText(c[0]!.value)}`.trim();
      return c.length > 1 ? tt('prepare.sum.filterMany', { first, count: c.length - 1 }) : first;
    }
    case 'select':
      return tt(s.mode === 'drop' ? 'prepare.sum.drop' : 'prepare.sum.keep', { count: ((s.columns as string[]) ?? []).length });
    case 'rename':
      return (s.renames ?? []).map((r) => `${r.from || '?'} -> ${r.to || '?'}`).join(', ') || tt('prepare.sum.renameNone');
    case 'group_by':
      return tt('prepare.sum.group', { by: list(s.keys) || tt('prepare.sum.everything'), count: (s.aggregations ?? []).length });
    case 'pivot':
      return tt('prepare.sum.pivot', { columns: String(s.columns || '?'), values: s.values || '?' });
    case 'unpivot':
      return tt('prepare.sum.unpivot', { count: (s.value_columns ?? []).length });
    case 'compute':
      return `${s.name || '?'} = ${s.expression || '?'}`;
    case 'sort':
      return (s.by ?? []).map((b) => `${b.column || '?'} ${b.ascending ? '↑' : '↓'}`).join(', ');
    case 'dedupe':
      return (s.columns as string[] | undefined)?.length ? tt('prepare.sum.dedupeBy', { by: list(s.columns) }) : tt('prepare.sum.dedupeAll');
    case 'sample':
      return s.fraction != null
        ? tt('prepare.sum.sampleShare', { pct: Math.round(s.fraction * 1000) / 10 })
        : tt('prepare.sum.sampleRows', { count: s.n ?? 0 });
  }
}

