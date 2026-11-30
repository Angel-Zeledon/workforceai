/**
 * "Fairness": how the model treats groups of people, measured on the holdout only.
 * The person picks protected attributes; the server returns per-group numbers,
 * gap measures with ok / review / risk verdicts, and honest hints. Nothing is applied.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Scale, TriangleAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatDate, formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import type {
  Disparity,
  FairnessAttribute,
  FairnessGroup,
  FairnessState,
  Verdict,
} from './fairnessTypes';

const PILL: Record<Verdict, string> = {
  ok: 'pill-success',
  review: 'pill-warn',
  risk: 'pill-danger',
  unknown: 'pill-neutral',
};

/** Metrics shown as percentage points (differences of rates). */
const POINTS = new Set([
  'demographic_parity_difference',
  'equal_opportunity_difference',
  'equalized_odds_difference',
  'error_rate_gap',
]);

const METRIC_HELP: Record<string, HelpId> = {
  demographic_parity_difference: 'runs.fairnessParity',
  demographic_parity_ratio: 'runs.fairnessFourFifths',
  equal_opportunity_difference: 'runs.fairnessOpportunity',
  equalized_odds_difference: 'runs.fairnessOdds',
  error_rate_gap: 'runs.fairnessErrorGap',
  mean_error_gap: 'runs.fairnessBias',
  error_ratio: 'runs.fairnessErrorGap',
};

const METRIC_ORDER = [
  'demographic_parity_difference',
  'demographic_parity_ratio',
  'equal_opportunity_difference',
  'equalized_odds_difference',
  'error_rate_gap',
  'mean_error_gap',
  'error_ratio',
];

export function metricText(metric: string, value: number): string {
  return POINTS.has(metric) ? `${formatNumber(value * 100, { maximumFractionDigits: 1 })} pts` : formatNumber(value, { maximumFractionDigits: 2 });
}

function Verdicted({ verdict }: { verdict: Verdict }) {
  const { t } = useTranslation('runs');
  return <span className={PILL[verdict]}>{t(`fairness.verdict.${verdict}`)}</span>;
}

export function FairnessPanel({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const key = ['runs', runId, 'trials', trialId, 'fairness'];
  const state = useQuery({
    queryKey: key,
    queryFn: () => runsApi.trialFairness(runId, trialId),
    retry: false,
  });
  const [picked, setPicked] = useState<string[]>([]);
  const [positive, setPositive] = useState('');
  const stored = state.data?.analysis ?? null;

  // Start from what was analysed last time.
  useEffect(() => {
    if (stored) {
      setPicked(stored.attributes.map((a) => a.column));
      if (stored.positive_class) setPositive(stored.positive_class);
    }
  }, [stored]);

  const run = useMutation({
    mutationFn: () =>
      runsApi.runFairness(runId, trialId, {
        columns: picked.map((column) => ({ column })),
        positive_class: state.data?.task === 'classification' && positive ? positive : undefined,
      }),
    onSuccess: (analysis) => {
      qc.setQueryData<FairnessState>(key, (old) => (old ? { ...old, analysis } : old));
    },
  });

  if (state.isPending) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('fairness.loading')}</p>;
  if (state.error) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(state.error)}
      </p>
    );
  }
  const data = state.data;
  const max = data.max_attributes;
  const toggle = (c: string, on: boolean) =>
    setPicked((p) => (on ? (p.length < max ? [...p, c] : p) : p.filter((x) => x !== c)));

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('fairness.lead')}</p>

      <Card
        header={
          <>
            <Scale className="h-4 w-4 text-ink-500" aria-hidden />
            {t('fairness.pick')}
            <HelpTip id="runs.fairnessProtected" />
          </>
        }
      >
        <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">
          {t('fairness.pickHint', { count: max })}
        </p>
        <div className="flex flex-wrap gap-x-4 gap-y-2" role="group" aria-label={t('fairness.pick')}>
          {data.candidates.slice(0, 40).map((c) => (
            <label key={c.column} className="inline-flex items-center gap-2 text-sm">
              <Checkbox
                checked={picked.includes(c.column)}
                onChange={(on) => toggle(c.column, on)}
                disabled={!picked.includes(c.column) && picked.length >= max}
                aria-label={c.column}
              />
              <span>{c.column}</span>
              {c.suggested && <span className="pill-neutral">{t('fairness.suggested')}</span>}
              {c.is_age && <span className="text-xs text-ink-500">{t('fairness.agesBanded')}</span>}
            </label>
          ))}
        </div>
        {data.task === 'classification' && (data.classes?.length ?? 0) > 0 && (
          <label className="mt-3 flex items-center gap-2 text-sm">
            {t('fairness.positive')} <HelpTip id="runs.fairnessSelection" />
            <select
              className="input w-auto min-w-[8rem] py-1 text-sm"
              value={positive || data.default_positive_class || ''}
              onChange={(e) => setPositive(e.target.value)}
            >
              {data.classes?.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="mt-3 flex items-center gap-3">
          <Button
            variant="primary"
            disabled={picked.length === 0 || run.isPending}
            onClick={() => run.mutate()}
          >
            {run.isPending ? t('fairness.running') : stored ? t('fairness.rerun') : t('fairness.run')}
          </Button>
          {run.error && (
            <span role="alert" className="text-sm text-red-600 dark:text-red-400">
              {errorMessage(run.error)}
            </span>
          )}
        </div>
      </Card>

      {!stored && !run.isPending && (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('fairness.none')}
        </p>
      )}

      {stored && (
        <>
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {t('fairness.computed', {
              date: formatDate(stored.computed_at),
              rows: formatInteger(stored.rows_scored),
            })}
          </p>
          {stored.attributes.map((a) => (
            <AttributeCard key={a.column} attr={a} task={stored.task} positive={stored.positive_class} />
          ))}
        </>
      )}

      <div
        role="note"
        className="flex items-start gap-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-[12.5px] text-ink-700 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-200"
      >
        <Scale className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <span>
          <strong className="font-semibold">{t('fairness.euTitle')}</strong> {t('fairness.eu')}
        </span>
      </div>
    </div>
  );
}

function AttributeCard({
  attr,
  task,
  positive,
}: {
  attr: FairnessAttribute;
  task: string;
  positive: string | null;
}) {
  const { t } = useTranslation('runs');
  const metrics = METRIC_ORDER.filter((m) => attr.disparities[m]?.value != null);
  return (
    <Card
      header={
        <>
          <span>{attr.column}</span>
          <Verdicted verdict={attr.overall} />
          <span className="text-xs font-normal text-ink-500 dark:text-ink-400">
            {t(`fairness.grouping.${attr.grouping.kind}`, { defaultValue: '' })}
          </span>
        </>
      }
    >
      <p className="mb-3 text-[13px] text-ink-700 dark:text-ink-200">
        {t(`fairness.overall.${attr.overall}`)}
        {attr.is_model_input ? ` ${t('fairness.isInput')}` : ` ${t('fairness.notInput')}`}
      </p>

      {attr.warnings.length > 0 && (
        <ul className="mb-3 space-y-1.5">
          {attr.warnings.map((w) => (
            <li
              key={w.kind}
              className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[12.5px] text-amber-900 dark:border-amber-700/60 dark:bg-amber-950/40 dark:text-amber-100"
            >
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>
                {t(`fairness.warn.${w.kind}`, {
                  defaultValue: w.kind,
                  groups: (w.params.groups ?? []).slice(0, 4).join(', '),
                  columns: (w.params.columns ?? []).slice(0, 4).join(', '),
                  min: w.params.min_rows,
                  rows: w.params.rows,
                })}
              </span>
            </li>
          ))}
        </ul>
      )}

      <GroupTable groups={attr.groups} task={task} positive={positive} />

      {metrics.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[34rem] text-left text-[13px]">
            <caption className="sr-only">{t('fairness.metricsCaption')}</caption>
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">{t('fairness.measure')}</th>
                <th scope="col" className="py-1 pr-3 font-medium">{t('fairness.value')}</th>
                <th scope="col" className="py-1 pr-3 font-medium">{t('fairness.verdictCol')}</th>
                <th scope="col" className="py-1 font-medium">{t('fairness.limits')}</th>
              </tr>
            </thead>
            <tbody>
              {metrics.map((m) => (
                <MetricRow key={m} metric={m} d={attr.disparities[m]} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {attr.proxies.length > 0 && (
        <div className="mt-4">
          <h4 className="mb-1 flex items-center gap-1 text-[13px] font-semibold">
            {t('fairness.proxiesTitle')} <HelpTip id="runs.fairnessProxy" />
          </h4>
          <ul className="space-y-0.5 text-[13px]">
            {attr.proxies.map((p) => (
              <li key={p.column}>
                <code>{p.column}</code>:{' '}
                {t(`fairness.proxyLevel.${p.level}`)} ({formatPercent(p.strength, 0)})
              </li>
            ))}
          </ul>
        </div>
      )}

      {attr.what_if && (
        <div className="mt-4 text-[13px]">
          <h4 className="mb-1 flex items-center gap-1 font-semibold">
            {t('fairness.whatIfTitle')} <HelpTip id="runs.fairnessThresholds" />
          </h4>
          <p>
            {t('fairness.whatIf', {
              a: metricText('demographic_parity_difference', attr.what_if.demographic_parity_difference_before ?? 0),
              b: metricText('demographic_parity_difference', attr.what_if.demographic_parity_difference_after ?? 0),
              c: formatPercent(attr.what_if.accuracy_before, 1),
              d: formatPercent(attr.what_if.accuracy_after, 1),
            })}
          </p>
        </div>
      )}

      {attr.mitigations.length > 0 && (
        <div className="mt-4">
          <h4 className="mb-1 text-[13px] font-semibold">{t('fairness.mitTitle')}</h4>
          <ul className="list-disc space-y-1 pl-5 text-[13px]">
            {attr.mitigations.map((m) => (
              <li key={m.kind}>
                {t(`fairness.mit.${m.kind}`, {
                  defaultValue: m.kind,
                  columns: (m.params.columns ?? []).join(', '),
                })}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

function MetricRow({ metric, d }: { metric: string; d: Disparity }) {
  const { t } = useTranslation('runs');
  const th = d.threshold;
  const limits = t(th.kind === 'max' ? 'fairness.limitMax' : 'fairness.limitMin', {
    ok: metricText(metric, th.ok),
    review: metricText(metric, th.review),
  });
  return (
    <tr className="border-t border-[#f1f1f3] align-top dark:border-ink-800">
      <th scope="row" className="py-1.5 pr-3 font-normal">
        <span className="inline-flex items-center gap-1">
          {t(`fairness.metric.${metric}`)}
          <HelpTip id={METRIC_HELP[metric]} />
        </span>
        <span className="block text-xs text-ink-500 dark:text-ink-400">
          {t('fairness.between', { hi: d.highest, lo: d.lowest })}
        </span>
        {d.four_fifths_pass === false && (
          <span className="block text-xs text-red-600 dark:text-red-400">{t('fairness.fourFifthsFail')}</span>
        )}
      </th>
      <td className="py-1.5 pr-3 tabular-nums">{d.value == null ? '-' : metricText(metric, d.value)}</td>
      <td className="py-1.5 pr-3">
        <Verdicted verdict={d.verdict} />
      </td>
      <td className="py-1.5 text-xs text-ink-500 dark:text-ink-400">{limits}</td>
    </tr>
  );
}

function pct(v: number | null | undefined): string {
  return v == null ? '-' : formatPercent(v, 1);
}

function GroupTable({
  groups,
  task,
  positive,
}: {
  groups: FairnessGroup[];
  task: string;
  positive: string | null;
}) {
  const { t } = useTranslation('runs');
  const cls = task === 'classification';
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[30rem] text-left text-[13px]">
        <caption className="sr-only">
          {t('fairness.groupsCaption')}
          {positive ? ` (${positive})` : ''}
        </caption>
        <thead className="text-xs text-ink-500 dark:text-ink-400">
          <tr>
            <th scope="col" className="py-1 pr-3 font-medium">{t('fairness.col.group')}</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">{t('fairness.col.rows')}</th>
            {cls ? (
              <>
                <th scope="col" className="py-1 pr-3 text-right font-medium">{t('fairness.col.positiveRate')}</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">{t('fairness.col.selection')}</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">{t('fairness.col.accuracy')}</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">TPR</th>
                <th scope="col" className="py-1 pr-3 text-right font-medium">FPR</th>
                <th scope="col" className="py-1 text-right font-medium">{t('fairness.col.precision')}</th>
              </>
            ) : (
              <>
                <th scope="col" className="py-1 pr-3 text-right font-medium">{t('fairness.col.meanError')}</th>
                <th scope="col" className="py-1 text-right font-medium">{t('fairness.col.mae')}</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <tr key={g.value} className="border-t border-[#f1f1f3] dark:border-ink-800">
              <th scope="row" className="py-1.5 pr-3 font-normal">
                {g.value}
                {g.small && <span className="ml-1.5 pill-neutral">{t('fairness.tooSmall')}</span>}
              </th>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatInteger(g.n)}</td>
              {cls ? (
                <>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{pct(g.positive_rate)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{pct(g.selection_rate)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{pct(g.accuracy)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{pct(g.tpr)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{pct(g.fpr)}</td>
                  <td className="py-1.5 text-right tabular-nums">{pct(g.precision)}</td>
                </>
              ) : (
                <>
                  <td className="py-1.5 pr-3 text-right tabular-nums">
                    {formatNumber(g.mean_error ?? null, { maximumFractionDigits: 3 })}
                  </td>
                  <td className="py-1.5 text-right tabular-nums">
                    {formatNumber(g.mae ?? null, { maximumFractionDigits: 3 })}
                  </td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
