/** A step of the recipe: summary line, form, and what it did to the data. */
import type { ComponentType } from 'react';
import {
  Blend,
  Boxes,
  ChevronDown,
  ChevronsUpDown,
  CircleAlert,
  Columns3,
  Copy,
  FlaskConical,
  Hash,
  Layers,
  ListTree,
  Pencil,
  SlidersHorizontal,
  Table2,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import type {
  Condition,
  KeyPair,
  PrepColumn,
  PrepError,
  PrepOp,
  PrepStep,
  PrepStepReport,
  PrepWarning,
} from '@/api/dataprep';
import { localizeCode } from '@/api/errors';
import { formatInteger } from '@/i18n/format';
import { Select } from '@/components/ui/Select';
import { stepComplete, valueText } from './recipe.helpers';
import { FORMS, Field, useTt, type Tt } from './StepForms';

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

function plain(params: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params)) out[k] = Array.isArray(v) ? v.join(', ') : v;
  return out;
}

export function WarningLine({ w }: { w: PrepWarning }) {
  const tt = useTt();
  const key = `prepare.warn.${w.code}`;
  const text = tt(key, plain(w.params));
  const leak = w.code.startsWith('leak_');
  return (
    <li
      className={`flex items-start gap-2 rounded-lg px-2.5 py-2 text-[12.5px] ${
        leak
          ? 'bg-red-50 text-red-800 dark:bg-red-950/30 dark:text-red-200'
          : w.severity === 'info'
            ? 'bg-ink-50 text-ink-600 dark:bg-ink-800/50 dark:text-ink-300'
            : 'bg-amber-50 text-amber-900 dark:bg-amber-950/30 dark:text-amber-200'
      }`}
    >
      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>{text === key ? w.code : text}</span>
    </li>
  );
}

export function ErrorLine({ e }: { e: PrepError }) {
  return (
    <p role="alert" className="flex items-start gap-2 rounded-lg bg-red-50 px-2.5 py-2 text-[12.5px] text-red-800 dark:bg-red-950/30 dark:text-red-200">
      <CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>{localizeCode(e.code, e.params, e.message)}</span>
    </p>
  );
}

function cell(v: unknown): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Math.round(v * 1e6) / 1e6);
  return String(v);
}

export function PreviewTable({ columns, rows }: { columns: PrepColumn[]; rows: Array<Record<string, unknown>> }) {
  const tt = useTt();
  if (columns.length === 0) return null;
  return (
    <div className="overflow-x-auto rounded-lg border border-[#ececef] dark:border-ink-800">
      <table className="w-full min-w-max text-left text-[12px]" aria-label={tt('prepare.preview.aria')}>
        <thead>
          <tr className="border-b border-[#ececef] bg-ink-50 text-ink-500 dark:border-ink-800 dark:bg-ink-800/50 dark:text-ink-400">
            {columns.map((c) => (
              <th key={c.name} scope="col" className="whitespace-nowrap px-2.5 py-1.5 font-medium">
                {c.name}
                <span className="ml-1 font-normal text-ink-400">{tt(`prepare.type.${c.type}`)}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
          {rows.length === 0 && (
            <tr>
              <td colSpan={columns.length} className="px-2.5 py-3 text-center text-ink-500">
                {tt('prepare.preview.empty')}
              </td>
            </tr>
          )}
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => {
                const v = cell(r[c.name]);
                return (
                  <td key={c.name} className="max-w-[16rem] truncate whitespace-nowrap px-2.5 py-1.5 text-ink-800 dark:text-ink-100">
                    {v === '' ? <span className="text-ink-400">–</span> : v}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export interface StepCardProps {
  step: PrepStep;
  index: number;
  report: PrepStepReport | undefined;
  pending: boolean;
  open: boolean;
  disabled?: boolean;
  sources: string[];
  columnsOf: (ref: string) => string[];
  onToggle: () => void;
  onChange: (patch: Partial<PrepStep>) => void;
  onRemove: () => void;
}

export function StepCard({
  step,
  index,
  report,
  pending,
  open,
  disabled,
  sources,
  columnsOf,
  onToggle,
  onChange,
  onRemove,
}: StepCardProps) {
  const tt = useTt();
  const Icon = OP_ICONS[step.op];
  const Form = FORMS[step.op];
  const warnings = report?.warnings ?? [];
  const complete = stepComplete(step);
  const panel = `step-panel-${step.id}`;
  return (
    <li
      data-testid={`prep-step-${step.id}`}
      className="rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex items-stretch">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panel}
          onClick={onToggle}
          className="flex min-w-0 flex-1 items-center gap-2.5 rounded-[12px] px-3 py-2.5 text-left hover:bg-ink-50 dark:hover:bg-ink-800/50"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-50 text-[12px] font-semibold text-accent-700 dark:bg-accent-950/60 dark:text-accent-300">
            {index + 1}
          </span>
          <Icon className="h-4 w-4 shrink-0 text-ink-500 dark:text-ink-400" aria-hidden />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold text-ink-900 dark:text-ink-50">
              {tt(`prepare.ops.${step.op}.name`)}
            </span>
            <span className="block truncate text-[12px] text-ink-500 dark:text-ink-400">
              {complete ? stepSummary(step, tt) : tt('prepare.step.incomplete')}
            </span>
          </span>
          <span className="hidden shrink-0 text-right text-[12px] text-ink-600 dark:text-ink-300 sm:block">
            {report && !report.error ? (
              <span className="tabular-nums">
                {tt('prepare.step.rows', { from: formatInteger(report.rows_in), to: formatInteger(report.rows_out) })}
              </span>
            ) : pending && complete ? (
              <span className="text-ink-400">…</span>
            ) : null}
          </span>
          {report?.error ? (
            <CircleAlert className="h-4 w-4 shrink-0 text-red-600 dark:text-red-400" aria-label={tt('prepare.step.hasError')} />
          ) : warnings.length > 0 ? (
            <TriangleAlert className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" aria-label={tt('prepare.step.hasWarnings', { count: warnings.length })} />
          ) : null}
          <ChevronDown className={`h-4 w-4 shrink-0 text-ink-400 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
        </button>
      </div>
      {report && !report.error && (
        <p className="px-3 pb-2 text-[12px] tabular-nums text-ink-600 dark:text-ink-300 sm:hidden">
          {tt('prepare.step.rows', { from: formatInteger(report.rows_in), to: formatInteger(report.rows_out) })}
        </p>
      )}
      {open && (
        <div id={panel} className="space-y-3 border-t border-[#f1f1f3] px-3 py-3 dark:border-ink-800">
          <Field label={tt('prepare.step.from')}>
            <Select
              aria-label={tt('prepare.step.from')}
              value={step.source}
              disabled={disabled}
              onChange={(v) => onChange({ source: v })}
              options={sources.map((s) => ({ value: s, label: s }))}
            />
          </Field>
          <Form step={step} onChange={onChange} columnsOf={columnsOf} sources={sources} disabled={disabled} />
          {report?.error && <ErrorLine e={report.error} />}
          {warnings.length > 0 && (
            <ul className="space-y-1.5" aria-label={tt('prepare.warnings')}>
              {warnings.map((w, i) => (
                <WarningLine key={`${w.code}-${i}`} w={w} />
              ))}
            </ul>
          )}
          {report && !report.error && (
            <div className="space-y-1.5">
              <div className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {tt('prepare.preview.title', { count: report.preview.length })}
              </div>
              <PreviewTable columns={report.columns} rows={report.preview} />
            </div>
          )}
          <div className="flex justify-end">
            <button
              type="button"
              disabled={disabled}
              onClick={onRemove}
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[12.5px] font-medium text-red-700 hover:bg-red-50 disabled:opacity-40 dark:text-red-300 dark:hover:bg-red-950/30"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.step.remove')}
            </button>
          </div>
        </div>
      )}
    </li>
  );
}
