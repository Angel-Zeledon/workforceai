/** One form per Prepare-data operation. Plain controls, stacked on a phone. */
import type { ReactNode } from 'react';
import { Plus, X } from 'lucide-react';
import type {
  AggFn,
  AsOfDirection,
  Condition,
  FilterOperator,
  JoinHow,
  KeyPair,
  PrepStep,
} from '@/api/dataprep';
import { ListInput } from '@/components/ui/DraftInputs';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { valueText } from './recipe.helpers';
import { useTt } from './tt';

export interface FormProps {
  step: PrepStep;
  onChange: (patch: Partial<PrepStep>) => void;
  /** Columns of a table (input name or earlier step); empty when not known yet. */
  columnsOf: (ref: string) => string[];
  /** Names the step may read from. */
  sources: string[];
  disabled?: boolean;
}

export const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 placeholder:text-ink-400 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:opacity-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const ICON_BTN =
  'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-ink-500 hover:bg-ink-100 disabled:opacity-40 dark:text-ink-400 dark:hover:bg-ink-800';
const LINK_BTN =
  'inline-flex items-center gap-1 rounded-lg px-1.5 py-1 text-[12.5px] font-medium text-accent-700 hover:bg-accent-50 disabled:opacity-40 dark:text-accent-300 dark:hover:bg-accent-950/40';

export function Field({
  label,
  help,
  children,
  className = '',
}: {
  label: string;
  help?: HelpId;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="mb-1 flex items-center gap-1 text-[12px] font-medium text-ink-600 dark:text-ink-300">
        {label}
        {help ? <HelpTip id={help} /> : null}
      </div>
      {children}
    </div>
  );
}

/** A column picker: a list when the columns are known, a text box until then. */
export function ColSelect({
  value,
  onChange,
  columns,
  label,
  disabled,
  extra = [],
}: {
  value: string;
  onChange: (v: string) => void;
  columns: string[];
  label: string;
  disabled?: boolean;
  extra?: Array<{ value: string; label: string }>;
}) {
  const tt = useTt();
  if (columns.length === 0 && extra.length === 0) {
    return (
      <input
        className={INPUT}
        aria-label={label}
        value={value}
        disabled={disabled}
        placeholder={tt('prepare.form.columnName')}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }
  const options = [
    { value: '', label: tt('prepare.form.choose') },
    ...extra,
    ...columns.map((c) => ({ value: c, label: c })),
  ];
  if (value && !options.some((o) => o.value === value)) options.push({ value, label: value });
  return <Select aria-label={label} value={value} onChange={onChange} options={options} disabled={disabled} />;
}

/** Pick several columns: toggle chips. */
export function MultiCols({
  value,
  onChange,
  columns,
  label,
  disabled,
}: {
  value: string[];
  onChange: (v: string[]) => void;
  columns: string[];
  label: string;
  disabled?: boolean;
}) {
  const tt = useTt();
  if (columns.length === 0) {
    return (
      <ListInput
        className={INPUT}
        aria-label={label}
        disabled={disabled}
        value={value}
        placeholder={tt('prepare.form.columnsComma')}
        onChange={onChange}
      />
    );
  }
  const toggle = (c: string) => onChange(value.includes(c) ? value.filter((x) => x !== c) : [...value, c]);
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {columns.map((c) => {
        const on = value.includes(c);
        return (
          <button
            key={c}
            type="button"
            aria-pressed={on}
            disabled={disabled}
            onClick={() => toggle(c)}
            className={`max-w-full truncate rounded-full border px-2.5 py-1 text-[12px] ${
              on
                ? 'border-accent-600 bg-accent-50 font-medium text-accent-800 dark:border-accent-500 dark:bg-accent-950/50 dark:text-accent-200'
                : 'border-ink-200 bg-white text-ink-600 hover:bg-ink-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-300 dark:hover:bg-ink-800'
            }`}
          >
            {c}
          </button>
        );
      })}
    </div>
  );
}

function Row({ children, onRemove, label, disabled }: { children: ReactNode; onRemove?: () => void; label: string; disabled?: boolean }) {
  return (
    <div className="flex items-end gap-2">
      <div className="grid min-w-0 flex-1 grid-cols-1 gap-2 sm:grid-cols-[repeat(auto-fit,minmax(9rem,1fr))]">{children}</div>
      {onRemove ? (
        <button type="button" className={ICON_BTN} aria-label={label} disabled={disabled} onClick={onRemove}>
          <X className="h-4 w-4" aria-hidden />
        </button>
      ) : null}
    </div>
  );
}

const JOIN_HOW: JoinHow[] = ['inner', 'left', 'right', 'outer'];
const AGGS: AggFn[] = ['count', 'sum', 'mean', 'min', 'max', 'median', 'nunique', 'first', 'last'];
const OPERATORS: FilterOperator[] = [
  'eq',
  'ne',
  'gt',
  'gte',
  'lt',
  'lte',
  'contains',
  'not_contains',
  'startswith',
  'endswith',
  'in',
  'not_in',
  'is_null',
  'not_null',
];
const DIRECTIONS: AsOfDirection[] = ['backward', 'forward', 'nearest'];

// ------------------------------------------------------------------- join

export function JoinForm({ step, onChange, columnsOf, sources, disabled }: FormProps) {
  const tt = useTt();
  const keys = (step.keys ?? []) as KeyPair[];
  const asOf = step.as_of;
  const left = columnsOf(step.source);
  const right = step.with ? columnsOf(step.with) : [];
  const setKey = (i: number, patch: Partial<KeyPair>) =>
    onChange({ keys: keys.map((k, j) => (j === i ? { ...k, ...patch } : k)) });
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label={tt('prepare.join.with')} help="studio.dpJoinWith">
          <Select
            aria-label={tt('prepare.join.with')}
            value={step.with ?? ''}
            disabled={disabled}
            onChange={(v) => onChange({ with: v })}
            options={[{ value: '', label: tt('prepare.form.choose') }, ...sources.filter((s) => s !== step.source).map((s) => ({ value: s, label: s }))]}
          />
        </Field>
        <Field label={tt('prepare.join.how')} help="data.joinKind">
          <Select
            aria-label={tt('prepare.join.how')}
            value={step.how ?? 'left'}
            disabled={disabled || !!asOf}
            onChange={(v) => onChange({ how: v as JoinHow })}
            options={(asOf ? (['inner', 'left'] as JoinHow[]) : JOIN_HOW).map((h) => ({ value: h, label: tt(`prepare.join.how_${h}`) }))}
          />
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <label className="flex items-center gap-2 text-[12.5px] text-ink-700 dark:text-ink-200">
          <input
            type="checkbox"
            checked={!!asOf}
            disabled={disabled}
            onChange={(e) =>
              onChange(
                e.target.checked
                  ? { as_of: { left: '', right: '', direction: 'backward', tolerance_days: null }, how: step.how === 'inner' ? 'inner' : 'left', keys: [] }
                  : { as_of: null, keys: [{ left: '', right: '' }] },
              )
            }
          />
          {tt('prepare.join.byDate')}
        </label>
        <HelpTip id="data.asOfJoin" className="-ml-3" />
        <label className="flex items-center gap-2 text-[12.5px] text-ink-700 dark:text-ink-200">
          <input
            type="checkbox"
            checked={!!step.coerce_keys}
            disabled={disabled}
            onChange={(e) => onChange({ coerce_keys: e.target.checked })}
          />
          {tt('prepare.join.coerce')}
        </label>
        <HelpTip id="studio.dpCoerceKeys" className="-ml-3" />
      </div>
      {asOf && (
        <div className="grid grid-cols-1 gap-2 rounded-lg bg-ink-50 p-2.5 dark:bg-ink-800/50 sm:grid-cols-2">
          <Field label={tt('prepare.join.asOfLeft')} help="studio.dpAsOfColumn">
            <ColSelect label={tt('prepare.join.asOfLeft')} value={asOf.left} columns={left} disabled={disabled} onChange={(v) => onChange({ as_of: { ...asOf, left: v } })} />
          </Field>
          <Field label={tt('prepare.join.asOfRight')} help="studio.dpAsOfColumn">
            <ColSelect label={tt('prepare.join.asOfRight')} value={asOf.right} columns={right} disabled={disabled} onChange={(v) => onChange({ as_of: { ...asOf, right: v } })} />
          </Field>
          <Field label={tt('prepare.join.direction')} help="studio.dpAsOfDirection">
            <Select
              aria-label={tt('prepare.join.direction')}
              value={asOf.direction}
              disabled={disabled}
              onChange={(v) => onChange({ as_of: { ...asOf, direction: v as AsOfDirection } })}
              options={DIRECTIONS.map((d) => ({ value: d, label: tt(`prepare.join.dir_${d}`) }))}
            />
          </Field>
          <Field label={tt('prepare.join.tolerance')} help="studio.dpAsOfTolerance">
            <input
              className={INPUT}
              type="number"
              min={0}
              aria-label={tt('prepare.join.tolerance')}
              disabled={disabled}
              value={asOf.tolerance_days ?? ''}
              onChange={(e) => onChange({ as_of: { ...asOf, tolerance_days: e.target.value === '' ? null : Number(e.target.value) } })}
            />
          </Field>
        </div>
      )}
      <div className="space-y-2">
        <div className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {asOf ? tt('prepare.join.alsoMatch') : tt('prepare.join.keys')}
          {!asOf && <HelpTip id="data.joinKey" className="ml-1" />}
        </div>
        {keys.map((k, i) => (
          <Row key={i} label={tt('prepare.form.remove')} disabled={disabled} onRemove={asOf || keys.length > 1 ? () => onChange({ keys: keys.filter((_, j) => j !== i) }) : undefined}>
            <ColSelect label={tt('prepare.join.leftColumn')} value={k.left} columns={left} disabled={disabled} onChange={(v) => setKey(i, { left: v })} />
            <ColSelect label={tt('prepare.join.rightColumn')} value={k.right} columns={right} disabled={disabled} onChange={(v) => setKey(i, { right: v })} />
          </Row>
        ))}
        {keys.length < 8 && (
          <button type="button" className={LINK_BTN} disabled={disabled} onClick={() => onChange({ keys: [...keys, { left: '', right: '' }] })}>
            <Plus className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.join.addKey')}
          </button>
        )}
      </div>
    </div>
  );
}

export function UnionForm({ step, onChange, sources, disabled }: FormProps) {
  const tt = useTt();
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
      <Field label={tt('prepare.union.with')} help="studio.dpUnionWith">
        <Select
          aria-label={tt('prepare.union.with')}
          value={step.with ?? ''}
          disabled={disabled}
          onChange={(v) => onChange({ with: v })}
          options={[{ value: '', label: tt('prepare.form.choose') }, ...sources.filter((s) => s !== step.source).map((s) => ({ value: s, label: s }))]}
        />
      </Field>
      <Field label={tt('prepare.union.origin')} help="studio.dpUnionOrigin">
        <input
          className={INPUT}
          aria-label={tt('prepare.union.origin')}
          disabled={disabled}
          value={step.origin_column ?? ''}
          placeholder={tt('prepare.union.originPlaceholder')}
          onChange={(e) => onChange({ origin_column: e.target.value || null })}
        />
      </Field>
    </div>
  );
}

// ----------------------------------------------------------------- filter

export function FilterForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const cols = columnsOf(step.source);
  const conds = step.conditions ?? [];
  const set = (i: number, patch: Partial<Condition>) =>
    onChange({ conditions: conds.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  return (
    <div className="space-y-2.5">
      {conds.length > 1 && (
        <Field label={tt('prepare.filter.keepWhen')} help="studio.dpFilterMode">
          <Select
            aria-label={tt('prepare.filter.keepWhen')}
            value={String(step.mode ?? 'all')}
            disabled={disabled}
            onChange={(v) => onChange({ mode: v as 'all' | 'any' })}
            options={[
              { value: 'all', label: tt('prepare.filter.all') },
              { value: 'any', label: tt('prepare.filter.any') },
            ]}
          />
        </Field>
      )}
      {conds.map((c, i) => {
        const noValue = c.operator === 'is_null' || c.operator === 'not_null';
        const list = c.operator === 'in' || c.operator === 'not_in';
        return (
          <Row key={i} label={tt('prepare.form.remove')} disabled={disabled} onRemove={conds.length > 1 ? () => onChange({ conditions: conds.filter((_, j) => j !== i) }) : undefined}>
            <ColSelect label={tt('prepare.filter.column')} value={c.column} columns={cols} disabled={disabled} onChange={(v) => set(i, { column: v })} />
            <Select
              aria-label={tt('prepare.filter.operator')}
              value={c.operator}
              disabled={disabled}
              onChange={(v) => set(i, { operator: v as FilterOperator, value: v === 'in' || v === 'not_in' ? [] : valueText(c.value) })}
              options={OPERATORS.map((o) => ({ value: o, label: tt(`prepare.filter.op_${o}`) }))}
            />
            {!noValue && list && (
              <ListInput
                className={INPUT}
                aria-label={tt('prepare.filter.value')}
                disabled={disabled}
                value={Array.isArray(c.value) ? c.value.map(String) : []}
                placeholder={tt('prepare.filter.listPlaceholder')}
                onChange={(value) => set(i, { value })}
              />
            )}
            {!noValue && !list && (
              <input
                className={INPUT}
                aria-label={tt('prepare.filter.value')}
                disabled={disabled}
                value={valueText(c.value)}
                placeholder={tt('prepare.filter.value')}
                onChange={(e) => set(i, { value: e.target.value })}
              />
            )}
          </Row>
        );
      })}
      {conds.length < 20 && (
        <div className="flex items-center gap-1">
          <button type="button" className={LINK_BTN} disabled={disabled} onClick={() => onChange({ conditions: [...conds, { column: '', operator: 'eq', value: '' }] })}>
          <Plus className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.filter.add')}
        </button>
          <HelpTip id="studio.dpFilterCondition" />
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------- select / rename

export function SelectForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  return (
    <div className="space-y-2.5">
      <Field label={tt('prepare.select.mode')} help="studio.dpSelectMode">
        <Select
          aria-label={tt('prepare.select.mode')}
          value={String(step.mode ?? 'keep')}
          disabled={disabled}
          onChange={(v) => onChange({ mode: v as 'keep' | 'drop' })}
          options={[
            { value: 'keep', label: tt('prepare.select.keep') },
            { value: 'drop', label: tt('prepare.select.drop') },
          ]}
        />
      </Field>
      <Field label={tt('prepare.select.columns')} help="studio.dpSelectColumns">
        <MultiCols label={tt('prepare.select.columns')} value={(step.columns as string[]) ?? []} columns={columnsOf(step.source)} disabled={disabled} onChange={(v) => onChange({ columns: v })} />
      </Field>
    </div>
  );
}

export function RenameForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const items = step.renames ?? [];
  const set = (i: number, patch: { from?: string; to?: string }) =>
    onChange({ renames: items.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  return (
    <div className="space-y-2">
      {items.map((r, i) => (
        <Row key={i} label={tt('prepare.form.remove')} disabled={disabled} onRemove={items.length > 1 ? () => onChange({ renames: items.filter((_, j) => j !== i) }) : undefined}>
          <ColSelect label={tt('prepare.rename.from')} value={r.from} columns={columnsOf(step.source)} disabled={disabled} onChange={(v) => set(i, { from: v })} />
          <input className={INPUT} aria-label={tt('prepare.rename.to')} placeholder={tt('prepare.rename.to')} disabled={disabled} value={r.to} onChange={(e) => set(i, { to: e.target.value })} />
        </Row>
      ))}
      <div className="flex items-center gap-1">
        <button type="button" className={LINK_BTN} disabled={disabled} onClick={() => onChange({ renames: [...items, { from: '', to: '' }] })}>
        <Plus className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.rename.add')}
      </button>
        <HelpTip id="studio.dpRename" />
      </div>
    </div>
  );
}

// -------------------------------------------------------------- group by

export function GroupForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const cols = columnsOf(step.source);
  const aggs = step.aggregations ?? [];
  const set = (i: number, patch: Partial<(typeof aggs)[number]>) =>
    onChange({ aggregations: aggs.map((a, j) => (j === i ? { ...a, ...patch } : a)) });
  return (
    <div className="space-y-3">
      <Field label={tt('prepare.group.by')} help="data.groupBy">
        <MultiCols label={tt('prepare.group.by')} value={(step.keys as string[]) ?? []} columns={cols} disabled={disabled} onChange={(v) => onChange({ keys: v })} />
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{tt('prepare.group.byHint')}</p>
      </Field>
      <div className="space-y-2">
        <div className="flex items-center gap-1 text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {tt('prepare.group.calc')}
          <HelpTip id="studio.dpAggFn" />
        </div>
        {aggs.map((a, i) => (
          <Row key={i} label={tt('prepare.form.remove')} disabled={disabled} onRemove={aggs.length > 1 ? () => onChange({ aggregations: aggs.filter((_, j) => j !== i) }) : undefined}>
            <Select
              aria-label={tt('prepare.group.fn')}
              value={a.fn}
              disabled={disabled}
              onChange={(v) => set(i, { fn: v as AggFn, column: v !== 'count' && a.column === '*' ? '' : a.column })}
              options={AGGS.map((f) => ({ value: f, label: tt(`prepare.group.fn_${f}`) }))}
            />
            <ColSelect
              label={tt('prepare.group.column')}
              value={a.column}
              columns={cols}
              extra={a.fn === 'count' ? [{ value: '*', label: tt('prepare.group.allRows') }] : []}
              disabled={disabled}
              onChange={(v) => set(i, { column: v })}
            />
            <input className={INPUT} aria-label={tt('prepare.group.name')} placeholder={tt('prepare.group.namePlaceholder')} disabled={disabled} value={a.as ?? ''} onChange={(e) => set(i, { as: e.target.value })} />
          </Row>
        ))}
        <button type="button" className={LINK_BTN} disabled={disabled} onClick={() => onChange({ aggregations: [...aggs, { fn: 'sum', column: '', as: null }] })}>
          <Plus className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.group.add')}
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------- pivot / unpivot

export function PivotForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const cols = columnsOf(step.source);
  return (
    <div className="space-y-2.5">
      <Field label={tt('prepare.pivot.index')} help="studio.dpPivotIndex">
        <MultiCols label={tt('prepare.pivot.index')} value={step.index ?? []} columns={cols} disabled={disabled} onChange={(v) => onChange({ index: v })} />
      </Field>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Field label={tt('prepare.pivot.columns')} help="studio.dpPivotColumns">
          <ColSelect label={tt('prepare.pivot.columns')} value={String(step.columns ?? '')} columns={cols} disabled={disabled} onChange={(v) => onChange({ columns: v })} />
        </Field>
        <Field label={tt('prepare.pivot.values')} help="studio.dpPivotValues">
          <ColSelect label={tt('prepare.pivot.values')} value={step.values ?? ''} columns={cols} disabled={disabled} onChange={(v) => onChange({ values: v })} />
        </Field>
        <Field label={tt('prepare.pivot.agg')} help="studio.dpAggFn">
          <Select aria-label={tt('prepare.pivot.agg')} value={step.agg ?? 'sum'} disabled={disabled} onChange={(v) => onChange({ agg: v as AggFn })} options={AGGS.map((f) => ({ value: f, label: tt(`prepare.group.fn_${f}`) }))} />
        </Field>
      </div>
    </div>
  );
}

export function UnpivotForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const cols = columnsOf(step.source);
  return (
    <div className="space-y-2.5">
      <Field label={tt('prepare.unpivot.keep')} help="studio.dpUnpivotKeep">
        <MultiCols label={tt('prepare.unpivot.keep')} value={step.id_columns ?? []} columns={cols} disabled={disabled} onChange={(v) => onChange({ id_columns: v })} />
      </Field>
      <Field label={tt('prepare.unpivot.rows')} help="studio.dpUnpivotRows">
        <MultiCols label={tt('prepare.unpivot.rows')} value={step.value_columns ?? []} columns={cols.filter((c) => !(step.id_columns ?? []).includes(c))} disabled={disabled} onChange={(v) => onChange({ value_columns: v })} />
      </Field>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label={tt('prepare.unpivot.nameColumn')} help="studio.dpUnpivotName">
          <input className={INPUT} aria-label={tt('prepare.unpivot.nameColumn')} disabled={disabled} value={step.name_column ?? ''} onChange={(e) => onChange({ name_column: e.target.value })} />
        </Field>
        <Field label={tt('prepare.unpivot.valueColumn')} help="studio.dpUnpivotValue">
          <input className={INPUT} aria-label={tt('prepare.unpivot.valueColumn')} disabled={disabled} value={step.value_column ?? ''} onChange={(e) => onChange({ value_column: e.target.value })} />
        </Field>
      </div>
    </div>
  );
}

// -------------------------------------------------------------- compute

const FORMULA_EXAMPLES = [
  "if([amount] > 100, 'big', 'small')",
  'year(order_date)',
  '[price] * [quantity]',
  "contains(lower(name), 'ann')",
  'days_between(signup_date, order_date)',
];

export function ComputeForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const cols = columnsOf(step.source);
  const add = (text: string) => onChange({ expression: `${step.expression ?? ''}${text}` });
  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <Field label={tt('prepare.compute.name')} help="studio.dpComputeName">
          <input className={INPUT} aria-label={tt('prepare.compute.name')} disabled={disabled} value={step.name ?? ''} onChange={(e) => onChange({ name: e.target.value })} />
        </Field>
        <div className="flex items-end gap-1 pb-1.5">
        <label className="flex items-end gap-2 text-[12.5px] text-ink-700 dark:text-ink-200">
          <input type="checkbox" checked={!!step.overwrite} disabled={disabled} onChange={(e) => onChange({ overwrite: e.target.checked })} />
          {tt('prepare.compute.overwrite')}
        </label>
        <HelpTip id="studio.dpOverwrite" className="mb-0.5" />
        </div>
      </div>
      <Field label={tt('prepare.compute.formula')} help="data.formula">
        <textarea
          className={`${INPUT} min-h-[4.5rem] font-mono`}
          aria-label={tt('prepare.compute.formula')}
          disabled={disabled}
          spellCheck={false}
          maxLength={1000}
          value={step.expression ?? ''}
          placeholder={FORMULA_EXAMPLES[0]}
          onChange={(e) => onChange({ expression: e.target.value })}
        />
      </Field>
      {cols.length > 0 && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label={tt('prepare.compute.insertColumn')}>
          {cols.slice(0, 40).map((c) => (
            <button key={c} type="button" disabled={disabled} onClick={() => add(/^[A-Za-z_][A-Za-z0-9_]*$/.test(c) ? c : `[${c}]`)} className="max-w-full truncate rounded-md border border-ink-200 px-2 py-0.5 font-mono text-[11.5px] text-ink-600 hover:bg-ink-50 dark:border-ink-700 dark:text-ink-300 dark:hover:bg-ink-800">
              {c}
            </button>
          ))}
        </div>
      )}
      <details className="text-[12px] text-ink-600 dark:text-ink-300">
        <summary className="cursor-pointer font-medium">{tt('prepare.compute.helpTitle')}</summary>
        <p className="mt-1.5">{tt('prepare.compute.helpBody')}</p>
        <ul className="mt-1.5 space-y-1">
          {FORMULA_EXAMPLES.map((e) => (
            <li key={e}>
              <button type="button" disabled={disabled} className="rounded bg-ink-100 px-1.5 py-0.5 text-left font-mono text-[11.5px] hover:bg-ink-200 dark:bg-ink-800 dark:hover:bg-ink-700" onClick={() => onChange({ expression: e })}>
                {e}
              </button>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

// ------------------------------------------------- sort / dedupe / sample

export function SortForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  const items = step.by ?? [];
  const set = (i: number, patch: Partial<(typeof items)[number]>) =>
    onChange({ by: items.map((b, j) => (j === i ? { ...b, ...patch } : b)) });
  return (
    <div className="space-y-2">
      {items.map((b, i) => (
        <Row key={i} label={tt('prepare.form.remove')} disabled={disabled} onRemove={items.length > 1 ? () => onChange({ by: items.filter((_, j) => j !== i) }) : undefined}>
          <ColSelect label={tt('prepare.sort.column')} value={b.column} columns={columnsOf(step.source)} disabled={disabled} onChange={(v) => set(i, { column: v })} />
          <Select
            aria-label={tt('prepare.sort.direction')}
            value={b.ascending ? 'asc' : 'desc'}
            disabled={disabled}
            onChange={(v) => set(i, { ascending: v === 'asc' })}
            options={[
              { value: 'asc', label: tt('prepare.sort.asc') },
              { value: 'desc', label: tt('prepare.sort.desc') },
            ]}
          />
        </Row>
      ))}
      <div className="flex items-center gap-1">
        <button type="button" className={LINK_BTN} disabled={disabled} onClick={() => onChange({ by: [...items, { column: '', ascending: true }] })}>
        <Plus className="h-3.5 w-3.5" aria-hidden /> {tt('prepare.sort.add')}
      </button>
        <HelpTip id="studio.dpSort" />
      </div>
    </div>
  );
}

export function DedupeForm({ step, onChange, columnsOf, disabled }: FormProps) {
  const tt = useTt();
  return (
    <div className="space-y-2.5">
      <Field label={tt('prepare.dedupe.columns')} help="studio.dpDedupeColumns">
        <MultiCols label={tt('prepare.dedupe.columns')} value={(step.columns as string[]) ?? []} columns={columnsOf(step.source)} disabled={disabled} onChange={(v) => onChange({ columns: v })} />
        <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{tt('prepare.dedupe.hint')}</p>
      </Field>
      <Field label={tt('prepare.dedupe.keep')} help="studio.dpDedupeKeep">
        <Select
          aria-label={tt('prepare.dedupe.keep')}
          value={step.keep ?? 'first'}
          disabled={disabled}
          onChange={(v) => onChange({ keep: v as 'first' | 'last' | 'none' })}
          options={(['first', 'last', 'none'] as const).map((k) => ({ value: k, label: tt(`prepare.dedupe.keep_${k}`) }))}
        />
      </Field>
    </div>
  );
}

export function SampleForm({ step, onChange, disabled }: FormProps) {
  const tt = useTt();
  const byFraction = step.fraction != null;
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      <Field label={tt('prepare.sample.mode')} help="studio.dpSampleMode">
        <Select
          aria-label={tt('prepare.sample.mode')}
          value={byFraction ? 'fraction' : 'n'}
          disabled={disabled}
          onChange={(v) => onChange(v === 'fraction' ? { fraction: 0.1, n: null } : { n: 1000, fraction: null })}
          options={[
            { value: 'n', label: tt('prepare.sample.rows') },
            { value: 'fraction', label: tt('prepare.sample.share') },
          ]}
        />
      </Field>
      <Field label={byFraction ? tt('prepare.sample.shareLabel') : tt('prepare.sample.rowsLabel')} help="studio.dpSampleSize">
        <input
          className={INPUT}
          type="number"
          min={byFraction ? 0.001 : 1}
          max={byFraction ? 1 : undefined}
          step={byFraction ? 0.05 : 1}
          aria-label={byFraction ? tt('prepare.sample.shareLabel') : tt('prepare.sample.rowsLabel')}
          disabled={disabled}
          value={byFraction ? (step.fraction ?? '') : (step.n ?? '')}
          onChange={(e) => {
            const v = e.target.value === '' ? null : Number(e.target.value);
            onChange(byFraction ? { fraction: v } : { n: v });
          }}
        />
      </Field>
      <Field label={tt('prepare.sample.seed')} help="data.sampleSeed">
        <input className={INPUT} type="number" min={0} aria-label={tt('prepare.sample.seed')} disabled={disabled} value={step.seed ?? 0} onChange={(e) => onChange({ seed: Math.max(0, Number(e.target.value) || 0) })} />
      </Field>
    </div>
  );
}
