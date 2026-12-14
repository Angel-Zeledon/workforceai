/**
 * "Impact": what a model is worth per month with the person's own numbers.
 * An estimate from those numbers and the holdout rows, never a promise.
 */
import { useQuery } from '@tanstack/react-query';
import { Check, ClipboardCopy, Download, Info, TriangleAlert } from 'lucide-react';
import { useId, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { saveBlob } from '@/api/downloads';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import { DecisionPanel, DecisionUnavailable } from './DecisionPanel';
import { ImpactChart } from './ImpactChart';
import { useMoney } from './useMoney';
import { curveCsv, summaryCsv, summaryText, type SummaryRow } from './impactExport';
import {
  classificationImpact,
  errorImpact,
  type ClassificationImpact,
  type ErrorImpact,
  type TrialImpact,
} from './impactMath';
import {
  CURRENCIES,
  classificationInputs,
  errorInputs,
  impactKey,
  isConfigured,
  useImpactInputs,
  type ImpactSaved,
} from './impactState';

const UNSUPPORTED = ['clustering', 'anomaly'];

function Field({
  label,
  help,
  value,
  onChange,
  suffix,
  max,
}: {
  label: string;
  help: HelpId;
  value: string;
  onChange: (v: string) => void;
  suffix?: string;
  max?: number;
}) {
  const id = useId();
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1">
        <label htmlFor={id} className="text-sm font-medium text-ink-700 dark:text-ink-300">
          {label}
        </label>
        <HelpTip id={help} />
      </div>
      <div className="flex items-center gap-2">
        <input
          id={id}
          className="input"
          type="number"
          inputMode="decimal"
          min={0}
          max={max}
          step="any"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        {suffix ? <span className="shrink-0 text-[12px] text-ink-500 dark:text-ink-400">{suffix}</span> : null}
      </div>
    </div>
  );
}

export interface ImpactPanelProps {
  runId: string;
  trialId: string;
}

export function ImpactPanel({ runId, trialId }: ImpactPanelProps) {
  const { t } = useTranslation('runs');
  const run = useQuery({ queryKey: ['runs', runId], queryFn: () => runsApi.get(runId) });
  const snap = (run.data?.snapshot ?? {}) as { task?: string };
  const task = snap.task ?? '';
  const key = impactKey(run.data?.pipeline_spec_id, run.data?.experiment_id);
  const inputs = useImpactInputs(run.data?.project_id, key);
  const [positive, setPositive] = useState<string | undefined>(undefined);
  const unsupported = UNSUPPORTED.includes(task);
  const data = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'impact', positive ?? ''],
    queryFn: () => runsApi.trialImpact(runId, trialId, positive),
    enabled: !!task && !unsupported,
    staleTime: 5 * 60_000,
    retry: false,
  });
  const d = inputs.draft;
  const money = useMoney(d.currency);

  if (unsupported) {
    return (
      <Card>
        <p role="status" className="flex items-start gap-2 text-[13px] text-ink-700 dark:text-ink-200">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {t(task === 'anomaly' ? 'impact.unavailable.anomaly' : 'impact.unavailable.clustering')}
        </p>
      </Card>
    );
  }
  const kind = data.data?.kind;
  const cls = data.data?.classification;
  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-[15px] font-semibold text-ink-900 dark:text-ink-50">{t('impact.title')}</h3>
        <p className="mt-0.5 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('impact.lead')}</p>
      </div>
      <Card
        header={
          <>
            {t('impact.yourNumbers')}
            <span aria-live="polite" className="ml-auto text-[11.5px] font-normal text-ink-500 dark:text-ink-400">
              {inputs.status === 'saving' && t('impact.saving')}
              {inputs.status === 'saved' && t('impact.saved')}
              {inputs.status === 'error' && t('impact.saveFailed')}
            </span>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label={t('impact.f.cases')}
            help="runs.impactCases"
            value={d.cases}
            onChange={(v) => inputs.set({ cases: v })}
            suffix={t('impact.perMonth')}
          />
          <div>
            <div className="mb-1.5 flex items-center gap-1">
              <label htmlFor="impact-currency" className="text-sm font-medium text-ink-700 dark:text-ink-300">
                {t('impact.f.currency')}
              </label>
              <HelpTip id="runs.impactCurrency" />
            </div>
            <select
              id="impact-currency"
              className="input"
              value={d.currency}
              onChange={(e) => inputs.set({ currency: e.target.value })}
            >
              {CURRENCIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          {kind === 'regression' || kind === 'forecast' ? (
            <>
              <Field
                label={t(kind === 'forecast' ? 'impact.f.overForecast' : 'impact.f.over')}
                help="runs.impactOver"
                value={d.overCost}
                onChange={(v) => inputs.set({ overCost: v })}
                suffix={t('impact.perUnit')}
              />
              <Field
                label={t(kind === 'forecast' ? 'impact.f.underForecast' : 'impact.f.under')}
                help="runs.impactUnder"
                value={d.underCost}
                onChange={(v) => inputs.set({ underCost: v })}
                suffix={t('impact.perUnit')}
              />
            </>
          ) : (
            <>
              <Field label={t('impact.f.value')} help="runs.impactValue" value={d.value} onChange={(v) => inputs.set({ value: v })} suffix={t('impact.each')} />
              <Field label={t('impact.f.actCost')} help="runs.impactActCost" value={d.actCost} onChange={(v) => inputs.set({ actCost: v })} suffix={t('impact.each')} />
              <Field label={t('impact.f.missCost')} help="runs.impactMissCost" value={d.missCost} onChange={(v) => inputs.set({ missCost: v })} suffix={t('impact.each')} />
              <Field label={t('impact.f.success')} help="runs.impactSuccess" value={d.successPct} onChange={(v) => inputs.set({ successPct: v })} suffix="%" max={100} />
              <Field label={t('impact.f.tnValue')} help="runs.impactTn" value={d.tnValue} onChange={(v) => inputs.set({ tnValue: v })} suffix={t('impact.each')} />
              <Field label={t('impact.f.capacity')} help="runs.impactCapacity" value={d.capacity} onChange={(v) => inputs.set({ capacity: v })} suffix={t('impact.perMonth')} />
            </>
          )}
        </div>
        {cls && cls.classes.length > 2 ? (
          <div className="mt-3 max-w-xs">
            <div className="mb-1.5 flex items-center gap-1">
              <label htmlFor="impact-class" className="text-sm font-medium text-ink-700 dark:text-ink-300">
                {t('impact.f.positiveClass')}
              </label>
              <HelpTip id="runs.impactClass" />
            </div>
            <select id="impact-class" className="input" value={cls.positive_class} onChange={(e) => setPositive(e.target.value)}>
              {cls.classes.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </Card>

      {data.isPending && (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('impact.loading')}
        </p>
      )}
      {data.isError && (
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {errorMessage(data.error)}
        </p>
      )}
      {data.data && <Result data={data.data} saved={d} money={money} runId={runId} trialId={trialId} />}
    </div>
  );
}

function Result({
  data,
  saved,
  money,
  runId,
  trialId,
}: {
  data: TrialImpact;
  saved: ImpactSaved;
  money: (v: number) => string;
  runId: string;
  trialId: string;
}) {
  const { t } = useTranslation('runs');
  const configured = isConfigured(data.kind, saved);
  const cls = useMemo(
    () => (data.classification ? classificationImpact(data.classification, classificationInputs(saved)) : null),
    [data.classification, saved],
  );
  const err = useMemo(
    () => (data.errors ? errorImpact(data.errors.model, data.errors.baseline, errorInputs(saved)) : null),
    [data.errors, saved],
  );
  if (!configured) {
    return (
      <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">
        {t(data.kind === 'classification' ? 'impact.fillIn.classification' : 'impact.fillIn.error')}
      </p>
    );
  }
  if (data.kind === 'classification') {
    if (!cls) return <p role="status" className="text-[13px]">{t('impact.noPositives')}</p>;
    return (
      <ClassificationResult
        data={data}
        impact={cls}
        money={money}
        positive={data.classification?.positive_class ?? ''}
        saved={saved}
        runId={runId}
        trialId={trialId}
        yesNo={(data.classification?.classes.length ?? 0) === 2}
      />
    );
  }
  if (!err) return <p role="status" className="text-[13px]">{t('impact.noRows')}</p>;
  return (
    <div className="space-y-4">
      <ErrorResult data={data} impact={err} money={money} />
      <DecisionUnavailable />
    </div>
  );
}

function Warnings({ items }: { items: ReadonlyArray<'small_holdout' | 'few_positives' | 'few_negatives' | 'wide_range'> }) {
  const { t } = useTranslation('runs');
  if (items.length === 0) return null;
  const text = {
    small_holdout: t('impact.warn.small_holdout'),
    few_positives: t('impact.warn.few_positives'),
    few_negatives: t('impact.warn.few_negatives'),
    wide_range: t('impact.warn.wide_range'),
  };
  return (
    <div
      role="note"
      className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900 dark:border-amber-700/60 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <ul className="space-y-1">
        {items.map((w) => (
          <li key={w}>{text[w]}</li>
        ))}
      </ul>
    </div>
  );
}

function Stat({ label, value, sub, help, bad }: { label: ReactNode; value: string; sub?: string; help?: HelpId; bad?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="inline-flex items-center gap-1 text-[11.5px] text-ink-500 dark:text-ink-400">
        {label}
        {help ? <HelpTip id={help} /> : null}
      </dt>
      <dd className={`font-mono text-[17px] tabular-nums ${bad ? 'text-danger-600 dark:text-danger-400' : 'text-ink-900 dark:text-ink-50'}`}>
        {value}
      </dd>
      {sub ? <dd className="text-[11.5px] text-ink-500 dark:text-ink-400">{sub}</dd> : null}
    </div>
  );
}

function Actions({ text, csv }: { text: string; csv: string }) {
  const { t } = useTranslation('runs');
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        icon={copied ? Check : ClipboardCopy}
        onClick={() => {
          void navigator.clipboard?.writeText(text).then(
            () => {
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            },
            () => undefined,
          );
        }}
      >
        {copied ? t('impact.copied') : t('impact.copy')}
      </Button>
      <Button icon={Download} onClick={() => saveBlob(new Blob([csv], { type: 'text/csv;charset=utf-8' }), 'impact.csv')}>
        {t('impact.downloadCsv')}
      </Button>
    </div>
  );
}

function Footnote({ rows }: { rows: number }) {
  const { t } = useTranslation('runs');
  return (
    <p className="text-[12px] text-ink-500 dark:text-ink-400" data-testid="impact-estimate-note">
      {t('impact.estimateNote', { count: rows, rows: formatInteger(rows) })}
    </p>
  );
}

function ClassificationResult({
  data,
  impact,
  money,
  positive,
  saved,
  runId,
  trialId,
  yesNo,
}: {
  data: TrialImpact;
  impact: ClassificationImpact;
  money: (v: number) => string;
  positive: string;
  saved: ImpactSaved;
  runId: string;
  trialId: string;
  yesNo: boolean;
}) {
  const { t } = useTranslation('runs');
  const th = formatNumber(impact.best.threshold, { maximumFractionDigits: 2 });
  const people = (v: number) => formatInteger(Math.round(v));
  const rows: SummaryRow[] = [
    { label: t('impact.sum.positive'), value: positive },
    { label: t('impact.sum.threshold'), value: th },
    { label: t('impact.sum.net'), value: money(impact.best.net) },
    { label: t('impact.sum.range'), value: `${money(impact.range.low)} / ${money(impact.range.high)}` },
    { label: t('impact.sum.nothing'), value: money(impact.nothing) },
    { label: t('impact.sum.everyone'), value: money(impact.everyone) },
    ...(impact.baseline === null ? [] : [{ label: t('impact.sum.baseline'), value: money(impact.baseline) }]),
    { label: t('impact.sum.gain'), value: money(impact.gain) },
    { label: t('impact.sum.tp'), value: people(impact.confusion.tp) },
    { label: t('impact.sum.fp'), value: people(impact.confusion.fp) },
    { label: t('impact.sum.fn'), value: people(impact.confusion.fn) },
    { label: t('impact.sum.tn'), value: people(impact.confusion.tn) },
  ];
  const note = t('impact.estimateNote', { count: data.rows_scored, rows: formatInteger(data.rows_scored) });
  const table: Array<[string, number]> = [
    [t('impact.chart.nothing'), impact.nothing],
    [t('impact.chart.everyone'), impact.everyone],
    ...(impact.baseline === null ? [] : [[t('impact.chart.baseline'), impact.baseline] as [string, number]]),
    [t('impact.r.model', { threshold: th }), impact.best.net],
  ];
  return (
    <div className="space-y-4">
      <Warnings items={impact.warnings} />
      <Card>
        <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
          <Stat
            label={t('impact.r.net')}
            value={money(impact.best.net)}
            sub={t('impact.r.rangeLine', { low: money(impact.range.low), high: money(impact.range.high) })}
            help="runs.impactRange"
            bad={impact.best.net < 0}
          />
          <Stat label={t('impact.r.gain')} value={money(impact.gain)} sub={t('impact.r.gainSub')} bad={impact.gain < 0} />
          <Stat label={t('impact.r.threshold')} value={th} sub={t('impact.r.thresholdSub')} help="runs.impactThreshold" />
        </dl>
        <p className="mt-3 text-[12.5px] text-ink-600 dark:text-ink-300">
          {impact.gain > 0 ? t('impact.r.beats') : t('impact.r.doesNotBeat')}
        </p>
      </Card>
      <Card header={t('impact.r.compare')}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <caption className="sr-only">{t('impact.r.compare')}</caption>
            <thead>
              <tr className="text-[11.5px] text-ink-500 dark:text-ink-400">
                <th scope="col" className="py-1 pr-3 font-medium">{t('impact.r.option')}</th>
                <th scope="col" className="py-1 text-right font-medium">{t('impact.r.perMonth')}</th>
              </tr>
            </thead>
            <tbody className="font-mono tabular-nums">
              {table.map(([label, v], i) => (
                <tr key={label} className={`border-t border-ink-100 dark:border-ink-800 ${i === table.length - 1 ? 'font-semibold' : ''}`}>
                  <th scope="row" className="py-1.5 pr-3 font-sans font-normal">{label}</th>
                  <td className="py-1.5 text-right">{money(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card header={t('impact.r.people', { threshold: th })}>
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Stat label={t('impact.r.tp')} value={people(impact.confusion.tp)} />
          <Stat label={t('impact.r.fp')} value={people(impact.confusion.fp)} />
          <Stat label={t('impact.r.fn')} value={people(impact.confusion.fn)} />
          <Stat label={t('impact.r.tn')} value={people(impact.confusion.tn)} />
        </dl>
        <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">
          {t('impact.r.prevalence', { pct: formatPercent(impact.prevalence) })}
        </p>
      </Card>
      {yesNo ? (
        <DecisionPanel runId={runId} trialId={trialId} impact={impact} saved={saved} money={money} positive={positive} />
      ) : (
        <>
          <Card header={t('impact.chart.title')}>
            <ImpactChart impact={impact} money={money} />
          </Card>
          <DecisionUnavailable />
        </>
      )}
      <p className="flex items-start gap-2 text-[12.5px] text-ink-600 dark:text-ink-300">
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> {t('impact.recommendOnly', { threshold: th })}
      </p>
      <Actions
        text={summaryText(t('impact.sum.title'), rows, note)}
        csv={
          summaryCsv(rows, [t('impact.sum.item'), t('impact.sum.value')]) +
          '\r\n' +
          curveCsv(impact, ['threshold', 'catch_rate', 'false_alarm_rate', 'net_per_month'])
        }
      />
      <Footnote rows={data.rows_scored} />
    </div>
  );
}

function ErrorResult({ data, impact, money }: { data: TrialImpact; impact: ErrorImpact; money: (v: number) => string }) {
  const { t } = useTranslation('runs');
  const baseName = t(data.errors?.baseline_kind === 'naive' ? 'impact.baselineNaive' : 'impact.baselineMean');
  const units = (v: number) => formatNumber(v, { maximumSignificantDigits: 3 });
  const rows: SummaryRow[] = [
    { label: t('impact.sum.modelCost'), value: money(impact.model.monthly) },
    { label: t('impact.sum.modelRange'), value: `${money(impact.model.range.low)} / ${money(impact.model.range.high)}` },
    { label: baseName, value: money(impact.baseline.monthly) },
    { label: t('impact.sum.saving'), value: money(impact.saving) },
    { label: t('impact.sum.savingRange'), value: `${money(impact.savingRange.low)} / ${money(impact.savingRange.high)}` },
  ];
  const note = t('impact.estimateNote', { count: data.rows_scored, rows: formatInteger(data.rows_scored) });
  return (
    <div className="space-y-4">
      <Warnings items={impact.warnings} />
      <Card>
        <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
          <Stat
            label={t('impact.r.modelCost')}
            value={money(impact.model.monthly)}
            sub={t('impact.r.rangeLine', { low: money(impact.model.range.low), high: money(impact.model.range.high) })}
            help="runs.impactRange"
          />
          <Stat
            label={t('impact.r.baselineCost', { baseline: baseName })}
            value={money(impact.baseline.monthly)}
            sub={t('impact.r.rangeLine', { low: money(impact.baseline.range.low), high: money(impact.baseline.range.high) })}
          />
          <Stat
            label={t('impact.r.saving')}
            value={money(impact.saving)}
            sub={t('impact.r.savingRangeLine', { low: money(impact.savingRange.low), high: money(impact.savingRange.high) })}
            bad={impact.saving < 0}
          />
        </dl>
        <p className="mt-3 text-[12.5px] text-ink-600 dark:text-ink-300">
          {t('impact.r.avgErrors', { over: units(impact.model.overUnits), under: units(impact.model.underUnits) })}
        </p>
      </Card>
      <Actions text={summaryText(t('impact.sum.title'), rows, note)} csv={summaryCsv(rows, [t('impact.sum.item'), t('impact.sum.value')])} />
      <Footnote rows={data.rows_scored} />
    </div>
  );
}
