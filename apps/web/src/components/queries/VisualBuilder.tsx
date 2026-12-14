import { useTranslation } from 'react-i18next';
import { Plus, Trash2 } from 'lucide-react';
import type { QueryAggFn, QueryColumn, QueryFilterOp, QueryParamDef } from '@/api/queryTypes';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { AGG_FUNCS, FILTER_OPS, type BuilderState } from './queryUtils';

interface Props {
  tables: string[];
  columns: QueryColumn[];
  state: BuilderState;
  params: QueryParamDef[];
  onChange: (state: BuilderState) => void;
  onTable: (table: string) => void;
}

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

/** Pick a table, columns, totals, filters, grouping and sorting; the page compiles it to SQL. */
export function VisualBuilder({ tables, columns, state, params, onChange, onTable }: Props) {
  const { t } = useTranslation('queries');
  const colOpts = [{ value: '', label: '-' }, ...columns.map((c) => ({ value: c.name, label: c.name }))];
  const set = (patch: Partial<BuilderState>) => onChange({ ...state, ...patch });
  const toggle = (list: string[], name: string) =>
    list.includes(name) ? list.filter((n) => n !== name) : [...list, name];
  const fnOpts = AGG_FUNCS.map((f) => ({ value: f, label: t(`visual.funcs.${f}`) }));
  const opOpts = FILTER_OPS.map((o) => ({ value: o, label: t(`visual.ops.${o}`) }));
  const paramOpts = [
    { value: '', label: t('visual.noParam') },
    ...params.map((p) => ({ value: p.name, label: `:${p.name}` })),
  ];

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-1.5">
        <label htmlFor="vb-table" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.table')}
        </label>
        <HelpTip id="data.queryVisual" />
      </div>
      <Select
        id="vb-table"
        options={[{ value: '', label: t('visual.pickTable') }, ...tables.map((n) => ({ value: n, label: n }))]}
        value={state.table}
        onChange={onTable}
      />

      <fieldset className="space-y-1">
        <legend className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.columns')} <HelpTip id="data.queryColumns" />
        </legend>
        <p className="text-xs text-ink-500">{t('visual.columnsHint')}</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {columns.map((c) => (
            <label key={c.name} className="flex items-center gap-1.5 text-[13px] text-ink-700 dark:text-ink-200">
              <input
                type="checkbox"
                checked={state.columns.includes(c.name)}
                onChange={() => set({ columns: toggle(state.columns, c.name) })}
              />
              {c.name}
            </label>
          ))}
        </div>
      </fieldset>

      <section className="space-y-2" aria-label={t('visual.aggregates')}>
        <h4 className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.aggregates')} <HelpTip id="data.queryTotals" />
        </h4>
        {state.aggregates.map((a, i) => (
          <div key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[10rem_1fr_1fr_auto]">
            <Select
              aria-label={t('visual.aggFn')}
              options={fnOpts}
              value={a.fn}
              onChange={(v) =>
                set({ aggregates: state.aggregates.map((x, j) => (j === i ? { ...x, fn: v as QueryAggFn } : x)) })
              }
            />
            <Select
              aria-label={t('visual.aggColumn')}
              options={colOpts}
              value={a.column}
              onChange={(v) => set({ aggregates: state.aggregates.map((x, j) => (j === i ? { ...x, column: v } : x)) })}
            />
            <input
              aria-label={t('visual.aggAs')}
              placeholder={t('visual.aggAs')}
              className={INPUT}
              value={a.as}
              onChange={(e) =>
                set({ aggregates: state.aggregates.map((x, j) => (j === i ? { ...x, as: e.target.value } : x)) })
              }
            />
            <Button
              icon={Trash2}
              aria-label={t('visual.remove')}
              onClick={() => set({ aggregates: state.aggregates.filter((_, j) => j !== i) })}
            />
          </div>
        ))}
        <Button
          icon={Plus}
          onClick={() => set({ aggregates: [...state.aggregates, { fn: 'count', column: '', as: '' }] })}
        >
          {t('visual.addAggregate')}
        </Button>
      </section>

      <section className="space-y-2" aria-label={t('visual.filters')}>
        <h4 className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.filters')} <HelpTip id="data.queryFilters" />
          <span className="font-normal text-ink-500">
            ({t('visual.filterParam')} <HelpTip id="data.queryFilterParam" />)
          </span>
        </h4>
        {state.filters.map((f, i) => {
          const patch = (p: Partial<typeof f>) =>
            set({ filters: state.filters.map((x, j) => (j === i ? { ...x, ...p } : x)) });
          const noValue = f.op === 'is_null' || f.op === 'not_null';
          return (
            <div key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_10rem_1fr_1fr_auto]">
              <Select aria-label={t('visual.filterColumn')} options={colOpts} value={f.column} onChange={(v) => patch({ column: v })} />
              <Select
                aria-label={t('visual.filterOp')}
                options={opOpts}
                value={f.op}
                onChange={(v) => patch({ op: v as QueryFilterOp })}
              />
              {noValue ? (
                <span />
              ) : (
                <input
                  aria-label={t('visual.filterValue')}
                  className={INPUT}
                  value={f.value}
                  disabled={!!f.param}
                  onChange={(e) => patch({ value: e.target.value })}
                />
              )}
              {f.op === 'between' && !f.param ? (
                <input
                  aria-label={t('visual.filterValue2')}
                  className={INPUT}
                  value={f.value2}
                  onChange={(e) => patch({ value2: e.target.value })}
                />
              ) : noValue ? (
                <span />
              ) : (
                <Select
                  aria-label={t('visual.filterParam')}
                  options={paramOpts}
                  value={f.param}
                  onChange={(v) => patch({ param: v })}
                />
              )}
              <Button
                icon={Trash2}
                aria-label={t('visual.remove')}
                onClick={() => set({ filters: state.filters.filter((_, j) => j !== i) })}
              />
            </div>
          );
        })}
        <Button
          icon={Plus}
          onClick={() =>
            set({ filters: [...state.filters, { column: '', op: 'eq', value: '', value2: '', param: '' }] })
          }
        >
          {t('visual.addFilter')}
        </Button>
      </section>

      <fieldset className="space-y-1">
        <legend className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.groupBy')} <HelpTip id="data.queryGroupBy" />
        </legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {columns.map((c) => (
            <label key={c.name} className="flex items-center gap-1.5 text-[13px] text-ink-700 dark:text-ink-200">
              <input
                type="checkbox"
                checked={state.groupBy.includes(c.name)}
                onChange={() => set({ groupBy: toggle(state.groupBy, c.name) })}
              />
              {c.name}
            </label>
          ))}
        </div>
      </fieldset>

      <section className="space-y-2" aria-label={t('visual.orderBy')}>
        <h4 className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('visual.orderBy')} <HelpTip id="data.querySort" />
        </h4>
        {state.orderBy.map((o, i) => (
          <div key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_10rem_auto]">
            <input
              aria-label={t('visual.orderBy')}
              className={INPUT}
              list="vb-order-cols"
              value={o.by}
              onChange={(e) => set({ orderBy: state.orderBy.map((x, j) => (j === i ? { ...x, by: e.target.value } : x)) })}
            />
            <Select
              aria-label={t('visual.direction')}
              options={[
                { value: 'asc', label: t('visual.asc') },
                { value: 'desc', label: t('visual.desc') },
              ]}
              value={o.direction}
              onChange={(v) =>
                set({ orderBy: state.orderBy.map((x, j) => (j === i ? { ...x, direction: v as 'asc' | 'desc' } : x)) })
              }
            />
            <Button
              icon={Trash2}
              aria-label={t('visual.remove')}
              onClick={() => set({ orderBy: state.orderBy.filter((_, j) => j !== i) })}
            />
          </div>
        ))}
        <datalist id="vb-order-cols">
          {[...columns.map((c) => c.name), ...state.aggregates.map((a) => a.as).filter(Boolean)].map((n) => (
            <option key={n} value={n} />
          ))}
        </datalist>
        <Button icon={Plus} onClick={() => set({ orderBy: [...state.orderBy, { by: '', direction: 'asc' }] })}>
          {t('visual.addOrder')}
        </Button>
      </section>

      <div className="max-w-[10rem] space-y-1">
        <div className="flex items-center gap-1.5">
          <label htmlFor="vb-limit" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {t('visual.limit')}
          </label>
          <HelpTip id="data.queryLimit" />
        </div>
        <input
          id="vb-limit"
          inputMode="numeric"
          className={INPUT}
          value={state.limit}
          onChange={(e) => set({ limit: e.target.value.replace(/\D/g, '') })}
        />
      </div>
    </div>
  );
}
