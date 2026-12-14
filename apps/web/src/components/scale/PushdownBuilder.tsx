/** Choose columns, filters and totals that run inside the database, and preview the SQL and first rows. */

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { scaleApi, type PushdownSpec } from '@/api/scale';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] dark:border-ink-700 dark:bg-ink-900';
const OPS = ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'in', 'not_in', 'is_null', 'not_null'] as const;
const FNS = ['count', 'sum', 'mean', 'min', 'max', 'nunique'] as const;

interface FilterRow {
  column: string;
  op: string;
  value: string;
}
interface AggRow {
  fn: string;
  column: string;
}

const list = (s: string) =>
  s
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean);

/** The spec the server expects; empty parts are left out. */
// eslint-disable-next-line react-refresh/only-export-components
export function buildSpec(columns: string, filters: FilterRow[], groupBy: string, aggs: AggRow[]): Partial<PushdownSpec> {
  const spec: Partial<PushdownSpec> = {};
  if (list(columns).length) spec.columns = list(columns);
  const fs = filters
    .filter((f) => f.column.trim())
    .map((f) => {
      if (f.op === 'is_null' || f.op === 'not_null') return { column: f.column.trim(), op: f.op };
      if (f.op === 'in' || f.op === 'not_in') return { column: f.column.trim(), op: f.op, value: list(f.value) };
      return { column: f.column.trim(), op: f.op, value: f.value };
    });
  if (fs.length) spec.filters = fs;
  if (list(groupBy).length) spec.group_by = list(groupBy);
  const as = aggs.filter((a) => a.column.trim() || a.fn === 'count').map((a) => ({ fn: a.fn, column: a.column.trim() || '*' }));
  if (as.length) spec.aggregations = as;
  return spec;
}

export function PushdownBuilder({
  dataSourceId,
  onSpec,
}: {
  dataSourceId: string;
  onSpec: (spec: Partial<PushdownSpec>) => void;
}) {
  const { t } = useTranslation('data');
  const [columns, setColumns] = useState('');
  const [filters, setFilters] = useState<FilterRow[]>([]);
  const [groupBy, setGroupBy] = useState('');
  const [aggs, setAggs] = useState<AggRow[]>([]);
  const spec = buildSpec(columns, filters, groupBy, aggs);
  const preview = useMutation({ mutationFn: () => scaleApi.pushdownPreview(dataSourceId, spec) });
  const upd = (next: { c?: string; f?: FilterRow[]; g?: string; a?: AggRow[] }) => {
    const c = next.c ?? columns;
    const f = next.f ?? filters;
    const g = next.g ?? groupBy;
    const a = next.a ?? aggs;
    if (next.c !== undefined) setColumns(c);
    if (next.f) setFilters(f);
    if (next.g !== undefined) setGroupBy(g);
    if (next.a) setAggs(a);
    onSpec(buildSpec(c, f, g, a));
  };
  return (
    <div className="space-y-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700" data-testid="pushdown-builder">
      <p className="text-xs text-ink-500">{t('scale.pushdown.lead')}</p>
      <HelpField label={t('scale.pushdown.columns')} help="data.scalePushdownColumns">
        {(id) => (
          <input
            id={id}
            className={INPUT}
            value={columns}
            placeholder={t('scale.pushdown.columnsPlaceholder')}
            onChange={(e) => upd({ c: e.target.value })}
          />
        )}
      </HelpField>
      <div className="space-y-2">
        <div className="flex items-center gap-1 text-sm">
          {t('scale.pushdown.filters')}
          <HelpTip id="data.scalePushdownFilters" />
        </div>
        {filters.map((f, i) => (
          <div key={i} className="grid grid-cols-3 gap-2">
            <input
              aria-label={t('scale.pushdown.filterColumn')}
              className={INPUT}
              value={f.column}
              onChange={(e) => upd({ f: filters.map((x, j) => (j === i ? { ...x, column: e.target.value } : x)) })}
            />
            <select
              aria-label={t('scale.pushdown.filterOp')}
              className={INPUT}
              value={f.op}
              onChange={(e) => upd({ f: filters.map((x, j) => (j === i ? { ...x, op: e.target.value } : x)) })}
            >
              {OPS.map((o) => (
                <option key={o} value={o}>
                  {t(`scale.pushdown.ops.${o}`)}
                </option>
              ))}
            </select>
            <div className="flex gap-1">
              <input
                aria-label={t('scale.pushdown.filterValue')}
                className={INPUT}
                value={f.value}
                disabled={f.op === 'is_null' || f.op === 'not_null'}
                onChange={(e) => upd({ f: filters.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) })}
              />
              <Button onClick={() => upd({ f: filters.filter((_, j) => j !== i) })}>{t('scale.pushdown.remove')}</Button>
            </div>
          </div>
        ))}
        <Button onClick={() => upd({ f: [...filters, { column: '', op: 'eq', value: '' }] })}>
          {t('scale.pushdown.addFilter')}
        </Button>
      </div>
      <HelpField label={t('scale.pushdown.groupBy')} help="data.scalePushdownGroup">
        {(id) => <input id={id} className={INPUT} value={groupBy} onChange={(e) => upd({ g: e.target.value })} />}
      </HelpField>
      <div className="space-y-2">
        <div className="flex items-center gap-1 text-sm">
          {t('scale.pushdown.aggs')}
          <HelpTip id="data.scalePushdownAgg" />
        </div>
        {aggs.map((a, i) => (
          <div key={i} className="grid grid-cols-[8rem_1fr_auto] gap-2">
            <select
              aria-label={t('scale.pushdown.aggFn')}
              className={INPUT}
              value={a.fn}
              onChange={(e) => upd({ a: aggs.map((x, j) => (j === i ? { ...x, fn: e.target.value } : x)) })}
            >
              {FNS.map((fn) => (
                <option key={fn} value={fn}>
                  {t(`scale.pushdown.fns.${fn}`)}
                </option>
              ))}
            </select>
            <input
              aria-label={t('scale.pushdown.aggColumn')}
              className={INPUT}
              value={a.column}
              onChange={(e) => upd({ a: aggs.map((x, j) => (j === i ? { ...x, column: e.target.value } : x)) })}
            />
            <Button onClick={() => upd({ a: aggs.filter((_, j) => j !== i) })}>{t('scale.pushdown.remove')}</Button>
          </div>
        ))}
        <Button onClick={() => upd({ a: [...aggs, { fn: 'count', column: '' }] })}>{t('scale.pushdown.addAgg')}</Button>
      </div>
      <Button disabled={preview.isPending} onClick={() => preview.mutate()}>
        {t('scale.pushdown.preview')}
      </Button>
      {preview.error ? (
        <p role="alert" className="text-red-600 dark:text-red-400">
          {errorMessage(preview.error)}
        </p>
      ) : null}
      {preview.data ? (
        <div className="space-y-2">
          {preview.data.sql ? (
            <pre className="overflow-x-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-800" data-testid="pushdown-sql">
              {preview.data.sql}
            </pre>
          ) : null}
          <div className="overflow-x-auto">
            <table className="text-xs">
              <thead>
                <tr>
                  {preview.data.columns.map((c) => (
                    <th key={c} className="pr-3 text-left" data-i18n-ignore>
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.data.rows.map((r, i) => (
                  <tr key={i}>
                    {r.map((v, j) => (
                      <td key={j} className="pr-3" data-i18n-ignore>
                        {v == null ? '' : String(v)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
