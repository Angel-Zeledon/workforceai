import { Plus, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { PivotColumn, PivotSchema } from '@/api/pivot';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select, type SelectOption } from '@/components/ui/Select';
import {
  emptyDim,
  emptyFilter,
  emptyMeasure,
  needsValue,
  type DimState,
  type FilterState,
  type MeasureState,
} from './exploreSpec';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export function columnOptions(columns: PivotColumn[], kinds?: string[]): SelectOption[] {
  return columns.filter((c) => !kinds || kinds.includes(c.kind)).map((c) => ({ value: c.name, label: c.name }));
}

function RemoveButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="btn-ghost p-1.5" aria-label={label} onClick={onClick}>
      <X className="h-4 w-4" aria-hidden />
    </button>
  );
}

function AddButton({ label, onClick, disabled }: { label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" className="btn-secondary inline-flex items-center gap-1.5 self-start" onClick={onClick} disabled={disabled}>
      <Plus className="h-4 w-4" aria-hidden />
      {label}
    </button>
  );
}

// ------------------------------------------------------------------ dimensions

export function DimList({
  title,
  list,
  onChange,
  schema,
  max,
  addLabel,
  help,
}: {
  title: string;
  help: HelpId;
  list: DimState[];
  onChange: (next: DimState[]) => void;
  schema: PivotSchema;
  max: number;
  addLabel: string;
}) {
  const { t } = useTranslation('explore');
  // Some keys are built from server lists (units, operators, missing pieces): checked by explore.i18n.test.
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const set = (i: number, patch: Partial<DimState>) => onChange(list.map((d, k) => (k === i ? { ...d, ...patch } : d)));
  const kindOf = (name: string) => schema.columns.find((c) => c.name === name)?.kind;
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">
        <span className="inline-flex items-center gap-1">
          {title}
          <HelpTip id={help} />
        </span>
      </legend>
      {list.map((d, i) => {
        const kind = kindOf(d.column);
        const shapes: SelectOption[] = [{ value: 'none', label: t('dim.asIs') }];
        if (kind === 'datetime') {
          shapes.push({ value: 'bucket', label: t('dim.bucket') }, { value: 'part', label: t('dim.part') });
        }
        if (kind === 'numeric') shapes.push({ value: 'bins', label: t('dim.bins') });
        const units = d.shape === 'bucket' ? schema.buckets : schema.date_parts;
        return (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <Select
              className="min-w-[10rem] flex-1"
              aria-label={t('dim.field', { n: i + 1, group: title })}
              value={d.column}
              onChange={(v) => set(i, { ...emptyDim(v), topN: d.topN, other: d.other })}
              options={[{ value: '', label: t('dim.pick') }, ...columnOptions(schema.columns)]}
            />
            {shapes.length > 1 ? (
              <Select
                className="w-36"
                aria-label={t('dim.shape', { n: i + 1, group: title })}
                value={d.shape}
                onChange={(v) => set(i, { shape: v as DimState['shape'], unit: v === 'bucket' ? 'month' : v === 'part' ? 'month' : '' })}
                options={shapes}
              />
            ) : null}
            {shapes.length > 1 ? <HelpTip id="data.exploreGrouping" /> : null}
            {d.shape === 'bucket' || d.shape === 'part' ? (
              <Select
                className="w-32"
                aria-label={t('dim.unit', { n: i + 1, group: title })}
                value={d.unit}
                onChange={(v) => set(i, { unit: v })}
                options={units.map((u) => ({ value: u, label: tx(`units.${u}`, { defaultValue: u }) }))}
              />
            ) : null}
            {d.shape === 'bins' ? (
              <input
                type="number"
                min={2}
                max={50}
                className={`${INPUT} w-20`}
                aria-label={t('dim.binCount', { n: i + 1, group: title })}
                value={d.bins}
                onChange={(e) => set(i, { bins: Number(e.target.value) || 10 })}
              />
            ) : null}
            <input
              type="number"
              min={1}
              max={schema.limits.max_top_n}
              className={`${INPUT} w-24`}
              placeholder={t('dim.topN')}
              aria-label={t('dim.topNLabel', { n: i + 1, group: title })}
              value={d.topN}
              onChange={(e) => set(i, { topN: e.target.value })}
            />
            <HelpTip id="data.exploreTopN" />
            {d.topN ? (
              <label className="inline-flex items-center gap-1.5 text-[13px]">
                <input type="checkbox" checked={d.other} onChange={(e) => set(i, { other: e.target.checked })} />
                {t('dim.other')}
              </label>
            ) : null}
            <RemoveButton label={t('dim.remove', { n: i + 1, group: title })} onClick={() => onChange(list.filter((_, k) => k !== i))} />
          </div>
        );
      })}
      <AddButton label={addLabel} disabled={list.length >= max} onClick={() => onChange([...list, emptyDim()])} />
    </fieldset>
  );
}

// -------------------------------------------------------------------- measures

export function MeasureList({
  list,
  onChange,
  schema,
}: {
  list: MeasureState[];
  onChange: (next: MeasureState[]) => void;
  schema: PivotSchema;
}) {
  const { t } = useTranslation('explore');
  // Some keys are built from server lists (units, operators, missing pieces): checked by explore.i18n.test.
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const set = (i: number, patch: Partial<MeasureState>) => onChange(list.map((m, k) => (k === i ? { ...m, ...patch } : m)));
  const kinds: SelectOption[] = [
    { value: 'fn', label: t('measure.kindFn') },
    { value: 'ratio', label: t('measure.kindRatio') },
    ...(schema.metrics.length ? [{ value: 'metric', label: t('measure.kindMetric') }] : []),
  ];
  const numeric = columnOptions(schema.columns, ['numeric']);
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">
        <span className="inline-flex items-center gap-1">
          {t('measure.title')}
          <HelpTip id="data.exploreMeasures" />
        </span>
      </legend>
      {list.map((m, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <Select
            className="w-40"
            aria-label={t('measure.kind', { n: i + 1 })}
            value={m.kind}
            onChange={(v) => set(i, { ...emptyMeasure(), kind: v as MeasureState['kind'] })}
            options={kinds}
          />
          <HelpTip id="data.exploreMeasureKind" />
          {m.kind === 'fn' ? (
            <>
              <Select
                className="w-32"
                aria-label={t('measure.fn', { n: i + 1 })}
                value={m.fn}
                onChange={(v) => set(i, { fn: v })}
                options={schema.functions.map((f) => ({ value: f, label: tx(`fn.${f}`) }))}
              />
              <Select
                className="min-w-[10rem] flex-1"
                aria-label={t('measure.column', { n: i + 1 })}
                value={m.column}
                onChange={(v) => set(i, { column: v })}
                options={[
                  { value: '', label: m.fn === 'count' ? t('measure.rowsCount') : t('dim.pick') },
                  ...columnOptions(
                    schema.columns,
                    m.fn === 'sum' || m.fn === 'mean' || m.fn === 'median'
                      ? ['numeric']
                      : m.fn === 'min' || m.fn === 'max'
                        ? ['numeric', 'datetime']
                        : undefined,
                  ),
                ]}
              />
            </>
          ) : null}
          {m.kind === 'ratio' ? (
            <>
              <Select
                className="min-w-[9rem] flex-1"
                aria-label={t('measure.numerator', { n: i + 1 })}
                value={m.numerator}
                onChange={(v) => set(i, { numerator: v })}
                options={[{ value: '', label: t('measure.numeratorPick') }, ...numeric]}
              />
              <span aria-hidden>/</span>
              <Select
                className="min-w-[9rem] flex-1"
                aria-label={t('measure.denominator', { n: i + 1 })}
                value={m.denominator}
                onChange={(v) => set(i, { denominator: v })}
                options={[{ value: '', label: t('measure.denominatorPick') }, ...numeric]}
              />
            </>
          ) : null}
          {m.kind === 'metric' ? (
            <Select
              className="min-w-[12rem] flex-1"
              aria-label={t('measure.metric', { n: i + 1 })}
              value={m.metric}
              onChange={(v) => set(i, { metric: v })}
              options={[
                { value: '', label: t('measure.metricPick') },
                ...schema.metrics.map((x) => ({ value: x.slug, label: `${x.name} (v${x.version})` })),
              ]}
            />
          ) : null}
          {list.length > 1 ? (
            <RemoveButton label={t('measure.remove', { n: i + 1 })} onClick={() => onChange(list.filter((_, k) => k !== i))} />
          ) : null}
        </div>
      ))}
      <AddButton
        label={t('measure.add')}
        disabled={list.length >= schema.limits.max_measures}
        onClick={() => onChange([...list, emptyMeasure()])}
      />
    </fieldset>
  );
}

// --------------------------------------------------------------------- filters

export function FilterList({
  title,
  list,
  onChange,
  schema,
  max,
  help,
}: {
  title: string;
  help: HelpId;
  list: FilterState[];
  onChange: (next: FilterState[]) => void;
  schema: PivotSchema;
  max: number;
}) {
  const { t } = useTranslation('explore');
  // Some keys are built from server lists (units, operators, missing pieces): checked by explore.i18n.test.
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const set = (i: number, patch: Partial<FilterState>) => onChange(list.map((f, k) => (k === i ? { ...f, ...patch } : f)));
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-semibold">
        <span className="inline-flex items-center gap-1">
          {title}
          <HelpTip id={help} />
        </span>
      </legend>
      {list.map((f, i) => {
        const kind = schema.columns.find((c) => c.name === f.column)?.kind ?? 'categorical';
        const ops = schema.operators[kind] ?? [];
        return (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <Select
              className="min-w-[10rem] flex-1"
              aria-label={t('filter.field', { n: i + 1, group: title })}
              value={f.column}
              onChange={(v) => set(i, { column: v, op: 'eq', value: '', value2: '' })}
              options={[{ value: '', label: t('dim.pick') }, ...columnOptions(schema.columns)]}
            />
            <Select
              className="w-40"
              aria-label={t('filter.op', { n: i + 1, group: title })}
              value={f.op}
              onChange={(v) => set(i, { op: v })}
              options={ops.map((o) => ({ value: o, label: tx(`ops.${o}`, { defaultValue: o }) }))}
            />
            {needsValue(f.op) ? (
              <input
                className={`${INPUT} w-40`}
                aria-label={t('filter.value', { n: i + 1, group: title })}
                placeholder={f.op === 'in' || f.op === 'not_in' ? t('filter.listHint') : kind === 'datetime' ? t('filter.dateHint') : ''}
                value={f.value}
                onChange={(e) => set(i, { value: e.target.value })}
              />
            ) : null}
            {f.op === 'between' ? (
              <input
                className={`${INPUT} w-40`}
                aria-label={t('filter.value2', { n: i + 1, group: title })}
                value={f.value2}
                onChange={(e) => set(i, { value2: e.target.value })}
              />
            ) : null}
            <RemoveButton label={t('filter.remove', { n: i + 1, group: title })} onClick={() => onChange(list.filter((_, k) => k !== i))} />
          </div>
        );
      })}
      <AddButton label={t('filter.add')} disabled={list.length >= max} onClick={() => onChange([...list, emptyFilter()])} />
    </fieldset>
  );
}
