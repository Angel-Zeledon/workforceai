/**
 * One measure of a semantic model. Aggregate: calculation + column or expression + optional filters
 * (the Ask-your-data filter grammar, edited with the Explore filter rows); formula: formula text over
 * other measures; metric: a governed metric picked from the approved ones. Plus unit, currency,
 * decimals and a description.
 */
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { FilterState } from '@/components/explore/exploreSpec';
import type { AskMetricRef, AskSchema } from '@/api/askTypes';
import type { PivotColumn } from '@/api/pivot';
import type { SemanticAgg, SemanticEntity, SemanticMeasure, SemanticMeasureKind, SemanticUnit } from '@/api/semantic';
import { FilterList } from '@/components/explore/Editors';
import { Row, SelectField, TextField } from './fields';
import { joinFilters, splitFilters } from './semanticEditor';

const AGGS: SemanticAgg[] = ['sum', 'count', 'count_distinct', 'avg', 'min', 'max'];
const KINDS: SemanticMeasureKind[] = ['aggregate', 'formula', 'metric'];
const UNITS: SemanticUnit[] = ['money', 'count', 'percent', 'other'];

export function MeasureEditor({
  index,
  measure,
  entities,
  schemaOf,
  onChange,
  onRemove,
}: {
  index: number;
  measure: SemanticMeasure;
  entities: SemanticEntity[];
  /** Ask schema (columns, operators, approved metrics) per data source id. */
  schemaOf: (dataSourceId: string) => AskSchema | undefined;
  onChange: (change: Partial<SemanticMeasure>) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation('settings');
  const tt = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const m = measure;
  const entity = entities.find((e) => e.key === m.entity);
  const schema = entity ? schemaOf(entity.data_source_id) : undefined;
  const columns: PivotColumn[] = useMemo(() => (schema?.columns ?? []).map((c) => ({ name: c.name, kind: c.kind, distinct: c.distinct })), [schema]);
  // Rows being typed may be incomplete, so they live here; only complete ones reach the measure.
  const [initial] = useState(() => splitFilters(m.filters));
  const [rows, setRows] = useState<FilterState[]>(initial.editable);
  const kept = initial.kept;
  const metrics: AskMetricRef[] = schema?.metrics ?? [];
  const entityOpts = entities.map((e) => ({ value: e.key, label: e.label || e.key }));
  const colOpts = [{ value: '', label: '—' }, ...columns.map((c) => ({ value: c.name, label: c.name }))];
  const listId = `m-cols-${index}`;
  return (
    <div className="space-y-2">
      <Row label={t('semantic.removeRow')} onRemove={onRemove}>
        <TextField help="data.semanticKey" label={t('semantic.key')} value={m.key} onChange={(v) => onChange({ key: v })} />
        <TextField help="data.semanticMeasure" label={t('semantic.label')} value={m.label ?? ''} onChange={(v) => onChange({ label: v })} />
        <SelectField id={`m-kind-${index}`} help="data.semanticMeasure" label={t('semantic.kind')} value={m.kind} onChange={(v) => onChange({ kind: v as SemanticMeasureKind })} options={KINDS.map((k) => ({ value: k, label: tt(`semantic.kinds.${k}`) }))} />
        {m.kind !== 'formula' ? (
          <SelectField id={`m-ent-${index}`} help="data.semanticEntity" label={t('semantic.entity')} value={m.entity ?? ''} onChange={(v) => onChange({ entity: v })} options={[{ value: '', label: '—' }, ...entityOpts]} />
        ) : null}
        {m.kind === 'aggregate' ? (
          <>
            <SelectField id={`m-agg-${index}`} help="data.semanticAggregate" label={t('semantic.agg')} value={m.agg ?? 'sum'} onChange={(v) => onChange({ agg: v as SemanticAgg })} options={AGGS.map((a) => ({ value: a, label: tt(`semantic.aggs.${a}`) }))} />
            {m.agg === 'count_distinct' ? (
              <SelectField id={`m-col-${index}`} help="data.semanticAggregate" label={t('semantic.column')} value={m.column ?? ''} onChange={(v) => onChange({ column: v })} options={colOpts} />
            ) : m.agg !== 'count' ? (
              <>
                <TextField help="data.semanticAggregate" label={t('semantic.expression')} value={m.expression ?? ''} onChange={(v) => onChange({ expression: v })} list={listId} />
                <datalist id={listId}>
                  {columns.filter((c) => c.kind === 'numeric').map((c) => (
                    <option key={c.name} value={c.name} />
                  ))}
                </datalist>
              </>
            ) : null}
          </>
        ) : null}
        {m.kind === 'metric' ? (
          metrics.length ? (
            <SelectField
              id={`m-metric-${index}`}
              help="data.semanticMetricRef"
              label={t('semantic.metric')}
              value={m.metric ?? ''}
              onChange={(v) => onChange({ metric: v })}
              options={[{ value: '', label: '—' }, ...metrics.map((x) => ({ value: x.slug, label: `${x.name} (v${x.version})` }))]}
            />
          ) : (
            <TextField help="data.semanticMetricRef" label={t('semantic.metric')} value={m.metric ?? ''} onChange={(v) => onChange({ metric: v })} />
          )
        ) : null}
        {m.kind === 'formula' ? (
          <TextField help="data.semanticFormula" label={t('semantic.formula')} value={m.formula ?? ''} onChange={(v) => onChange({ formula: v })} className="min-w-[16rem] flex-[2]" />
        ) : null}
        <SelectField id={`m-unit-${index}`} help="data.semanticUnit" label={t('semantic.unit')} value={m.unit ?? 'other'} onChange={(v) => onChange({ unit: v as SemanticUnit, ...(v !== 'money' ? { currency: null } : {}) })} options={UNITS.map((u) => ({ value: u, label: tt(`semantic.units.${u}`) }))} />
        {m.unit === 'money' ? (
          <TextField help="bisem.measureCurrency" label={t('semantic.currency')} value={m.currency ?? ''} onChange={(v) => onChange({ currency: v.toUpperCase().slice(0, 3) || null })} className="w-24" />
        ) : null}
        <TextField
          help="bisem.measureDecimals"
          label={t('semantic.decimals')}
          type="number"
          value={m.decimals === null || m.decimals === undefined ? '' : String(m.decimals)}
          onChange={(v) => onChange({ decimals: v === '' ? null : Math.min(Math.max(Math.trunc(Number(v) || 0), 0), 6) })}
          className="w-24"
        />
        <TextField help="bisem.measureDescription" label={t('semantic.description')} value={m.description ?? ''} onChange={(v) => onChange({ description: v || null })} className="min-w-[14rem] flex-[2]" />
      </Row>
      {m.kind === 'aggregate' && schema ? (
        <div className="ml-2 border-l-2 border-ink-100 pl-3 dark:border-ink-800">
          <FilterList
            title={t('semantic.measureFilters')}
            help="bisem.measureFilters"
            list={rows}
            schema={{ columns, operators: schema.operators }}
            max={schema.limits.max_filters}
            onChange={(next) => {
              setRows(next);
              onChange({ filters: joinFilters(next, kept, columns) });
            }}
          />
          {kept.length ? <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('semantic.keptFilters', { count: kept.length })}</p> : null}
        </div>
      ) : null}
      {m.kind === 'aggregate' && !schema && m.entity ? <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('semantic.filtersNeedSource')}</p> : null}
    </div>
  );
}
