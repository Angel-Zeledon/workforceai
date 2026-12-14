/**
 * "Why it changed": pick a number and two periods (or two segments) of a
 * dataset, see which segments moved it, optionally let the workspace's AI
 * rewrite the summary, and save it as a summary that refreshes by itself.
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { BookmarkPlus, Loader2, Search, Sparkles } from 'lucide-react';
import { driversApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { metricsApi } from '@/api/metrics';
import type { DriversResult, DriversSchema } from '@/api/types';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { DigestDialog } from './DigestDialog';
import { DigestList } from './DigestList';
import { DriversResultView } from './DriversResultView';
import {
  buildConfig,
  defaultDraft,
  draftIssue,
  driverMetrics,
  ratioColumns,
  type CompareMode,
  type DraftPreference,
  type DriversDraft,
  type MeasureKind,
} from './drivers.helpers';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'mb-1 flex items-center gap-1 text-[12px] font-medium text-ink-600 dark:text-ink-300';

export function DriversPanel({
  wsId,
  dataSourceId,
  canWrite,
  prefer,
}: {
  wsId: string;
  dataSourceId: string;
  canWrite: boolean;
  /** Number and date column to start with (a link that already named them). */
  prefer?: DraftPreference;
}) {
  const { t } = useTranslation('data');
  const schema = useQuery({
    queryKey: ['drivers', dataSourceId, 'schema'],
    queryFn: () => driversApi.schema(dataSourceId),
    staleTime: 60_000,
    retry: false,
  });
  if (schema.isPending) {
    return (
      <Card>
        <p className="text-sm text-ink-500">{t('drivers.loading')}</p>
      </Card>
    );
  }
  if (schema.error) {
    return <RetryErrorCard error={schema.error} onRetry={() => void schema.refetch()} />;
  }
  return <Loaded wsId={wsId} dataSourceId={dataSourceId} canWrite={canWrite} schema={schema.data} prefer={prefer} />;
}

function Loaded({
  wsId,
  dataSourceId,
  canWrite,
  schema,
  prefer,
}: {
  wsId: string;
  dataSourceId: string;
  canWrite: boolean;
  schema: DriversSchema;
  prefer?: DraftPreference;
}) {
  const { t } = useTranslation('data');
  const [draft, setDraft] = useState<DriversDraft>(() => defaultDraft(schema, prefer));
  const [result, setResult] = useState<DriversResult | null>(null);
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof DriversDraft>(key: K, value: DriversDraft[K]) =>
    setDraft((d) => ({ ...d, [key]: value }));
  const issue = draftIssue(draft);
  const config = useMemo(() => buildConfig(draft), [draft]);

  const run = useMutation({
    mutationFn: (mode: 'plain' | 'ai') =>
      mode === 'ai' ? driversApi.narrate(dataSourceId, config) : driversApi.analyze(dataSourceId, config),
    onSuccess: (r) => setResult(r),
  });

  const defined = useQuery({
    queryKey: ['metrics', wsId, dataSourceId],
    queryFn: () => metricsApi.list(wsId, dataSourceId),
    staleTime: 60_000,
    retry: false,
  });
  const definitions = driverMetrics(defined.data?.items ?? []);
  const ratioOptions = ratioColumns(schema, draft.metricColumn);
  const noMetric = schema.metrics.length === 0 && draft.metricColumn === '';
  const segValues = schema.columns.find((c) => c.name === draft.segmentColumn)?.values ?? [];
  const modes: { value: CompareMode; label: string; disabled?: boolean }[] = [
    { value: 'last_period', label: t('drivers.mode.last_period'), disabled: schema.date_columns.length === 0 },
    { value: 'trailing', label: t('drivers.mode.trailing'), disabled: schema.date_columns.length === 0 },
    { value: 'dates', label: t('drivers.mode.dates'), disabled: schema.date_columns.length === 0 },
    { value: 'segments', label: t('drivers.mode.segments'), disabled: schema.dimensions.length === 0 },
  ];

  return (
    <div className="space-y-4">
      <Card header={<span>{t('drivers.title')}</span>}>
        <p className="mb-3 text-sm text-ink-600 dark:text-ink-300">{t('drivers.intro')}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="drv-metric" className={LABEL}>
                {t('drivers.metric')}
              </label>
              <HelpTip id="data.driversMetric" />
            </div>
            <Select
              id="drv-metric"
              disabled={!!draft.definition}
              value={draft.metricColumn}
              onChange={(v) =>
                setDraft((d) => {
                  const others = ratioColumns(schema, v);
                  return {
                    ...d,
                    metricColumn: v,
                    measure: v === '' ? 'sum' : d.measure,
                    denominator: others.includes(d.denominator) ? d.denominator : (others[0] ?? ''),
                  };
                })
              }
              options={[
                { value: '', label: t('drivers.countRows') },
                ...schema.metrics.map((m) => ({ value: m, label: t('drivers.sumOf', { column: m }) })),
              ]}
            />
          </div>
          {definitions.length > 0 && (
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="drv-definition" className={LABEL}>
                  {t('drivers.definition')}
                </label>
                <HelpTip id="data.metricDefinition" />
              </div>
              <Select
                id="drv-definition"
                value={draft.definition ?? ''}
                onChange={(v) => set('definition', v)}
                options={[
                  { value: '', label: t('drivers.noDefinition') },
                  ...definitions.map((m) => ({ value: m.slug, label: m.name })),
                ]}
              />
            </div>
          )}
          {draft.mode !== 'segments' && (
            <div>
              <div className="flex items-center gap-1">
              <label htmlFor="drv-date" className={LABEL}>
                {t('drivers.dateColumn')}
              </label>
              <HelpTip id="data.drvDateColumn" />
              </div>
              <Select
                id="drv-date"
                value={draft.dateColumn}
                onChange={(v) => set('dateColumn', v)}
                options={schema.date_columns.map((c) => ({ value: c, label: c }))}
              />
            </div>
          )}
        </div>

        <div className="mt-3">
          <div className={`${LABEL} flex items-center gap-1`}>
            {t('drivers.compare')}
            <HelpTip id="data.drvCompare" />
          </div>
          <SegmentedControl
            aria-label={t('drivers.compare')}
            value={draft.mode}
            onChange={(v) => set('mode', v)}
            className="max-w-full overflow-x-auto"
            buttonClassName="shrink-0"
            options={modes}
          />
        </div>

        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {draft.mode === 'last_period' && (
            <div>
              <div className="flex items-center gap-1">
              <label htmlFor="drv-unit" className={LABEL}>
                {t('drivers.unit')}
              </label>
              <HelpTip id="data.drvUnit" />
              </div>
              <Select
                id="drv-unit"
                value={draft.unit}
                onChange={(v) => set('unit', v as DriversDraft['unit'])}
                options={(['week', 'month', 'quarter'] as const).map((u) => ({ value: u, label: t(`drivers.units.${u}`) }))}
              />
              <p className="mt-1 text-[12px] text-ink-500">{t('drivers.unitHint')}</p>
            </div>
          )}
          {(draft.mode === 'last_period' || draft.mode === 'trailing') && (
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="drv-basis" className={LABEL}>
                  {t('drivers.basis.label')}
                </label>
                <HelpTip id="data.driversBasis" />
              </div>
              <Select
                id="drv-basis"
                value={draft.mode === 'trailing' && draft.basis === 'auto' ? 'previous' : draft.basis}
                onChange={(v) => set('basis', v as DriversDraft['basis'])}
                options={(draft.mode === 'trailing' ? (['previous', 'year_ago'] as const) : (['auto', 'previous', 'year_ago'] as const)).map(
                  (b) => ({ value: b, label: t(`drivers.basis.${b}`) }),
                )}
              />
              <p className="mt-1 text-[12px] text-ink-500">{t('drivers.basis.hint')}</p>
            </div>
          )}
          {draft.mode === 'trailing' && (
            <div>
              <div className="flex items-center gap-1">
              <label htmlFor="drv-days" className={LABEL}>
                {t('drivers.days')}
              </label>
              <HelpTip id="data.drvDays" />
              </div>
              <Select
                id="drv-days"
                value={String(draft.days)}
                onChange={(v) => set('days', Number(v))}
                options={[7, 14, 28, 30, 90].map((d) => ({ value: String(d), label: t('drivers.lastDays', { count: d }) }))}
              />
              <p className="mt-1 text-[12px] text-ink-500">{t('drivers.daysHint')}</p>
            </div>
          )}
          {draft.mode === 'dates' && (
            <>
              <DateRange
                legend={t('drivers.baseline')}
                from={draft.baselineFrom}
                to={draft.baselineTo}
                onFrom={(v) => set('baselineFrom', v)}
                onTo={(v) => set('baselineTo', v)}
                idBase="drv-b"
              />
              <DateRange
                legend={t('drivers.current')}
                from={draft.currentFrom}
                to={draft.currentTo}
                onFrom={(v) => set('currentFrom', v)}
                onTo={(v) => set('currentTo', v)}
                idBase="drv-c"
              />
            </>
          )}
          {draft.mode === 'segments' && (
            <>
              <div>
                <div className="flex items-center gap-1">
                <label htmlFor="drv-segcol" className={LABEL}>
                  {t('drivers.segmentColumn')}
                </label>
                <HelpTip id="data.drvSegmentColumn" />
                </div>
                <Select
                  id="drv-segcol"
                  value={draft.segmentColumn}
                  onChange={(v) => {
                    const vals = schema.columns.find((c) => c.name === v)?.values ?? [];
                    setDraft((d) => ({ ...d, segmentColumn: v, baselineValue: vals[0] ?? '', currentValue: vals[1] ?? '' }));
                  }}
                  options={schema.dimensions.map((c) => ({ value: c, label: c }))}
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <div className="flex items-center gap-1">
                  <label htmlFor="drv-bval" className={LABEL}>
                    {t('drivers.baseline')}
                  </label>
                  <HelpTip id="data.drvBaselineValue" />
                  </div>
                  <Select
                    id="drv-bval"
                    value={draft.baselineValue}
                    onChange={(v) => set('baselineValue', v)}
                    options={segValues.map((v) => ({ value: v, label: v }))}
                  />
                </div>
                <div>
                  <div className="flex items-center gap-1">
                  <label htmlFor="drv-cval" className={LABEL}>
                    {t('drivers.current')}
                  </label>
                  <HelpTip id="data.drvCompareValue" />
                  </div>
                  <Select
                    id="drv-cval"
                    value={draft.currentValue}
                    onChange={(v) => set('currentValue', v)}
                    options={segValues.map((v) => ({ value: v, label: v }))}
                  />
                </div>
              </div>
            </>
          )}
        </div>

        <AdvancedSection formId="drivers" className="mt-3">
          <div className="grid gap-3 sm:grid-cols-2">
            {draft.metricColumn !== '' && !draft.definition && (
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="drv-measure" className={LABEL}>
                    {t('drivers.measure.label')}
                  </label>
                  <HelpTip id="data.driversRateMix" />
                </div>
                <Select
                  id="drv-measure"
                  value={draft.measure}
                  onChange={(v) => set('measure', v as MeasureKind)}
                  options={(['sum', 'average', 'ratio'] as const).map((m) => ({
                    value: m,
                    label: t(`drivers.measure.${m}`),
                    disabled: m === 'ratio' && ratioOptions.length === 0,
                  }))}
                />
              </div>
            )}
            {draft.metricColumn !== '' && !draft.definition && draft.measure === 'ratio' && (
              <div>
                <div className="flex items-center gap-1">
                <label htmlFor="drv-denominator" className={LABEL}>
                  {t('drivers.measure.denominator')}
                </label>
                <HelpTip id="data.drvDenominator" />
                </div>
                <Select
                  id="drv-denominator"
                  value={draft.denominator}
                  onChange={(v) => set('denominator', v)}
                  options={ratioOptions.map((c) => ({ value: c, label: c }))}
                />
              </div>
            )}
            {draft.metricColumn !== '' && !draft.definition && draft.measure === 'sum' && (schema.quantity_columns?.length ?? 0) > 0 && (
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor="drv-pvm" className={LABEL}>
                    {t('drivers.pvm.label')}
                  </label>
                  <HelpTip id="data.driversPvm" />
                </div>
                <Select
                  id="drv-pvm"
                  value={draft.pvmQuantity}
                  onChange={(v) => set('pvmQuantity', v)}
                  options={[
                    { value: '', label: t('drivers.pvm.off') },
                    ...(schema.quantity_columns ?? [])
                      .filter((c) => c !== draft.metricColumn)
                      .map((c) => ({ value: c, label: t('drivers.pvm.quantity', { column: c }) })),
                  ]}
                />
              </div>
            )}
            {draft.metricColumn !== '' && !draft.definition && draft.measure === 'sum' && draft.pvmQuantity !== '' && (schema.product_columns?.length ?? 0) > 0 && (
              <div>
                <div className="flex items-center gap-1">
                <label htmlFor="drv-pvm-product" className={LABEL}>
                  {t('drivers.pvm.product')}
                </label>
                <HelpTip id="data.drvPvmProduct" />
                </div>
                <Select
                  id="drv-pvm-product"
                  value={draft.pvmProduct}
                  onChange={(v) => set('pvmProduct', v)}
                  options={[
                    { value: '', label: t('drivers.pvm.noProduct') },
                    ...(schema.product_columns ?? []).map((c) => ({ value: c, label: c })),
                  ]}
                />
              </div>
            )}
            <div className="sm:col-span-2">
              <div className={LABEL}>
                {t('drivers.dimensions')}
                <HelpTip id="data.driversDimensions" />
              </div>
              <div className="flex flex-wrap gap-1.5" role="group" aria-label={t('drivers.dimensions')}>
                {schema.dimensions
                  .filter((c) => draft.mode !== 'segments' || c !== draft.segmentColumn)
                  .map((c) => {
                    const on = draft.dimensions.includes(c);
                    return (
                      <button
                        key={c}
                        type="button"
                        aria-pressed={on}
                        onClick={() =>
                          set('dimensions', on ? draft.dimensions.filter((x) => x !== c) : [...draft.dimensions, c].slice(0, schema.limits.max_dimensions))
                        }
                        className={`rounded-full border px-2.5 py-0.5 text-[12px] ${on ? 'border-accent-500 bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300' : 'border-ink-200 text-ink-600 dark:border-ink-700 dark:text-ink-300'}`}
                      >
                        <span data-i18n-ignore>{c}</span>
                      </button>
                    );
                  })}
              </div>
              <p className="mt-1 text-[12px] text-ink-500">{t('drivers.dimensionsHint')}</p>
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="drv-depth" className={LABEL}>
                  {t('drivers.depth')}
                </label>
                <HelpTip id="data.driversDepth" />
              </div>
              <Select
                id="drv-depth"
                value={String(draft.depth)}
                onChange={(v) => set('depth', Number(v))}
                options={[1, 2, 3].map((d) => ({ value: String(d), label: t('drivers.depthOption', { count: d }) }))}
              />
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label htmlFor="drv-support" className={LABEL}>
                  {t('drivers.support')}
                </label>
                <HelpTip id="data.driversSupport" />
              </div>
              <Select
                id="drv-support"
                value={String(draft.minSupportPct)}
                onChange={(v) => set('minSupportPct', Number(v))}
                options={[0.5, 1, 2, 5].map((p) => ({ value: String(p), label: `${p}%` }))}
              />
            </div>
          </div>
        </AdvancedSection>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            icon={run.isPending ? Loader2 : Search}
            disabled={run.isPending || issue !== null || noMetric}
            onClick={() => run.mutate('plain')}
          >
            {t('drivers.explain')}
          </Button>
          {issue ? <span className="text-[12px] text-ink-500">{t(`drivers.issue.${issue}`)}</span> : null}
        </div>
        {run.error ? (
          <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(run.error)}
          </p>
        ) : null}
      </Card>

      {result && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {canWrite && (
              <Button
                icon={run.isPending ? Loader2 : Sparkles}
                disabled={run.isPending || !schema.llm_available}
                title={schema.llm_available ? undefined : t('drivers.aiOff')}
                onClick={() => run.mutate('ai')}
              >
                {t('drivers.rewriteWithAi')}
              </Button>
            )}
            {canWrite && (
              <Button icon={BookmarkPlus} onClick={() => setSaving(true)}>
                {t('drivers.save')}
              </Button>
            )}
            {canWrite && !schema.llm_available ? <span className="text-[12px] text-ink-500">{t('drivers.aiOff')}</span> : null}
          </div>
          <DriversResultView result={result} />
        </>
      )}

      <DigestList wsId={wsId} dataSourceId={dataSourceId} canWrite={canWrite} />

      {saving && (
        <DigestDialog
          open
          wsId={wsId}
          dataSourceId={dataSourceId}
          config={config}
          llmAvailable={schema.llm_available}
          onClose={() => setSaving(false)}
        />
      )}
    </div>
  );
}

function DateRange({
  legend,
  from,
  to,
  onFrom,
  onTo,
  idBase,
}: {
  legend: string;
  from: string;
  to: string;
  onFrom: (v: string) => void;
  onTo: (v: string) => void;
  idBase: string;
}) {
  const { t } = useTranslation('data');
  return (
    <fieldset>
      <legend className={LABEL}>
        <WithHelp id="data.drvPeriod">{legend}</WithHelp>
      </legend>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label htmlFor={`${idBase}-from`} className="sr-only">
            {t('drivers.from')}
          </label>
          <input id={`${idBase}-from`} type="date" className={FIELD} value={from} onChange={(e) => onFrom(e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${idBase}-to`} className="sr-only">
            {t('drivers.to')}
          </label>
          <input id={`${idBase}-to`} type="date" className={FIELD} value={to} onChange={(e) => onTo(e.target.value)} />
        </div>
      </div>
    </fieldset>
  );
}
