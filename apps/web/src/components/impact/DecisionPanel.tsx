/**
 * "Decision": turn a yes/no model into money. Recommended threshold for the
 * person's numbers (and capacity), a what-if slider over every rule that was
 * priced, the people in plain words, and saving the choice for the model so a
 * deployment can answer yes/no with it.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Info, Save } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { decisionApi, type DecisionValuesBody } from '@/api/decision';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { formatInteger, formatNumber } from '@/i18n/format';
import { ImpactChart } from './ImpactChart';
import { NOBODY, peopleAt, plainRates, type ClassificationImpact, type ThresholdPoint } from './impactMath';
import { parseAmount, type ImpactSaved } from './impactState';

export function valuesBody(s: ImpactSaved): DecisionValuesBody {
  const pct = s.successPct.trim() === '' ? 100 : parseAmount(s.successPct);
  const cap = parseAmount(s.capacity);
  return {
    cases: parseAmount(s.cases),
    value: parseAmount(s.value),
    act_cost: parseAmount(s.actCost),
    miss_cost: parseAmount(s.missCost),
    tn_value: parseAmount(s.tnValue),
    success_pct: Math.min(100, pct),
    capacity: cap > 0 ? cap : null,
  };
}

export function DecisionPanel({
  runId,
  trialId,
  impact,
  saved,
  money,
  positive,
}: {
  runId: string;
  trialId: string;
  impact: ClassificationImpact;
  saved: ImpactSaved;
  money: (v: number) => string;
  positive: string;
}) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [mode, setMode] = useState<'threshold' | 'top'>('threshold');
  const [pickedTh, setPickedTh] = useState<number | null>(null);

  // Every rule that was priced, plus "act on nobody" when a capacity leaves nothing else.
  const steps: ThresholdPoint[] = useMemo(
    () => (impact.best.threshold === NOBODY ? [...impact.allPoints, impact.best] : impact.allPoints),
    [impact],
  );
  const best = impact.best;
  const index = useMemo(() => {
    const th = pickedTh ?? best.threshold;
    const i = steps.findIndex((p) => p.threshold === th);
    return i >= 0 ? i : steps.findIndex((p) => p.threshold === best.threshold);
  }, [steps, pickedTh, best.threshold]);
  // A different capacity or number can make the picked rule disappear: fall back to the best.
  useEffect(() => {
    if (pickedTh !== null && !steps.some((p) => p.threshold === pickedTh)) setPickedTh(null);
  }, [steps, pickedTh]);
  const point = steps[index] ?? best;
  const people = peopleAt(point, impact.prevalence, impact.cases);
  const rates = plainRates(point, impact.prevalence);
  const cap = parseAmount(saved.capacity);

  const stored = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'decision'],
    queryFn: () => decisionApi.get(runId, trialId),
    retry: false,
    staleTime: 60_000,
  });
  const save = useMutation({
    mutationFn: () => decisionApi.save(runId, trialId, { currency: saved.currency, values: valuesBody(saved), threshold: point.threshold }),
    onSuccess: (data) => qc.setQueryData(['runs', runId, 'trials', trialId, 'decision'], data),
  });
  const th = (v: number) => (v > 1 ? t('decision.nobody') : formatNumber(v, { maximumFractionDigits: 4 }));
  const person = (v: number) => formatInteger(Math.round(v));
  const vsNothing = point.net - impact.nothing;
  const sv = stored.data?.saved ? stored.data : null;
  const upToDate = !!sv && sv.threshold === point.threshold && sv.currency === saved.currency;
  const dirtyNumbers = !!sv && JSON.stringify(valuesBody(saved)) !== JSON.stringify({ ...valuesBody(saved), ...sv.values, capacity: sv.values?.capacity ?? null });

  return (
    <Card
      header={
        <>
          {t('decision.title')}
          <HelpTip id="runs.decisionOptimizer" />
        </>
      }
    >
      <div className="space-y-4" data-testid="decision-panel">
        <p className="max-w-prose text-[13px] text-ink-700 dark:text-ink-200">{t('decision.lead')}</p>

        <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-3">
          <Metric label={t('decision.profit')} value={money(point.net)} bad={point.net < 0} sub={t('decision.contacts', { count: Math.round(point.contacts), n: person(point.contacts) })} />
          <Metric label={t('decision.vsNothing')} value={money(vsNothing)} bad={vsNothing < 0} sub={t('decision.nothingIs', { value: money(impact.nothing) })} />
          <Metric
            label={t('decision.vsEveryone')}
            value={money(point.net - impact.everyone)}
            bad={point.net - impact.everyone < 0}
            sub={impact.everyoneFits ? t('decision.everyoneIs', { value: money(impact.everyone) }) : t('decision.everyoneOver', { value: money(impact.everyone) })}
          />
        </dl>

        <div>
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <label htmlFor="decision-threshold" className="text-sm font-medium text-ink-700 dark:text-ink-300">
              {t('decision.whatIf')}
            </label>
            <HelpTip id="runs.decisionWhatIf" />
            <span className="ml-auto font-mono text-[12.5px] tabular-nums text-ink-700 dark:text-ink-200" data-testid="decision-picked">
              {t('decision.thresholdIs', { value: th(point.threshold) })}
            </span>
          </div>
          <input
            id="decision-threshold"
            type="range"
            className="h-1 w-full cursor-pointer accent-accent-600"
            min={0}
            max={Math.max(0, steps.length - 1)}
            step={1}
            value={index}
            aria-valuetext={t('decision.sliderText', { threshold: th(point.threshold), n: person(point.contacts) })}
            onChange={(e) => {
              const p = steps[Number(e.target.value)];
              if (p) setPickedTh(p.threshold === best.threshold ? null : p.threshold);
            }}
          />
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-ink-500 dark:text-ink-400">
            <span>{t('decision.sliderHint')}</span>
            {pickedTh !== null ? (
              <button type="button" className="font-medium text-accent-700 hover:underline dark:text-accent-300" onClick={() => setPickedTh(null)}>
                {t('decision.useRecommended', { threshold: th(best.threshold) })}
              </button>
            ) : (
              <span className="font-medium text-accent-700 dark:text-accent-300">{t('decision.isRecommended')}</span>
            )}
          </div>
        </div>

        <div className="space-y-1 text-[13px] text-ink-800 dark:text-ink-100" data-testid="decision-words">
          {rates.ofHundredReal === null ? (
            <p>{t('decision.wordsNobody')}</p>
          ) : (
            <p>{t('decision.wordsReal', { x: Math.round(rates.ofHundredReal), positive })}</p>
          )}
          <p>{t('decision.wordsReach', { y: Math.round(rates.reached), positive })}</p>
          <p className="text-ink-600 dark:text-ink-300">
            {t('decision.wordsPeople', { tp: person(people.tp), fp: person(people.fp), fn: person(people.fn), tn: person(people.tn) })}
          </p>
        </div>

        {cap > 0 ? (
          <p role="note" className="flex items-start gap-2 text-[12.5px] text-ink-600 dark:text-ink-300">
            <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            {impact.capacityBinding ? t('decision.capacityBinds', { cap: person(cap) }) : t('decision.capacityFree', { cap: person(cap) })}
          </p>
        ) : null}

        <div>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <SegmentedControl
              aria-label={t('decision.chartMode')}
              value={mode}
              onChange={setMode}
              options={[
                { value: 'threshold', label: t('decision.byThreshold') },
                { value: 'top', label: t('decision.byTop') },
              ]}
            />
            <HelpTip id="runs.decisionTopN" />
          </div>
          <ImpactChart impact={impact} money={money} mode={mode} selected={point} capacity={cap > 0 ? cap : undefined} />
        </div>

        <div className="flex flex-wrap items-center gap-3 border-t border-ink-100 pt-3 dark:border-ink-800">
          <Button icon={Save} variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
            {t('decision.save')}
          </Button>
          <span aria-live="polite" className="text-[12.5px] text-ink-600 dark:text-ink-300">
            {save.isPending
              ? t('impact.saving')
              : save.isError
                ? null
                : sv
                  ? t(upToDate && !dirtyNumbers ? 'decision.savedNow' : 'decision.savedBefore', { threshold: th(sv.threshold ?? 0) })
                  : t('decision.notSaved')}
          </span>
          {save.isError ? (
            <span role="alert" className="text-[12.5px] text-danger-600 dark:text-danger-400">
              {errorMessage(save.error)}
            </span>
          ) : null}
        </div>
        <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('decision.deployHint')}</p>
      </div>
    </Card>
  );
}

function Metric({ label, value, sub, bad }: { label: string; value: string; sub?: string; bad?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11.5px] text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className={`font-mono text-[17px] tabular-nums ${bad ? 'text-danger-600 dark:text-danger-400' : 'text-ink-900 dark:text-ink-50'}`}>{value}</dd>
      {sub ? <dd className="text-[11.5px] text-ink-500 dark:text-ink-400">{sub}</dd> : null}
    </div>
  );
}

/** Shown instead of the optimizer for models that are not yes/no. */
export function DecisionUnavailable() {
  const { t } = useTranslation('runs');
  return (
    <p role="note" className="flex items-start gap-2 text-[12.5px] text-ink-600 dark:text-ink-300" data-testid="decision-unavailable">
      <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      {t('decision.yesNoOnly')}
    </p>
  );
}
