/** "Monthly impact" under the best model, once the person has set their numbers. */
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { formatInteger } from '@/i18n/format';
import { classificationImpact, errorImpact } from './impactMath';
import { useMoney } from './ImpactPanel';
import { classificationInputs, errorInputs, impactKey, isConfigured, useSavedImpact } from './impactState';

const SKIP = ['clustering', 'anomaly'];

export function ImpactLine({
  runId,
  trialId,
  task,
  projectId,
  pipelineId,
  experimentId,
}: {
  runId: string;
  trialId: string;
  task: string | undefined;
  projectId: string | null | undefined;
  pipelineId: string | null | undefined;
  experimentId: string | null | undefined;
}) {
  const { t } = useTranslation('runs');
  const saved = useSavedImpact(projectId, impactKey(pipelineId, experimentId)).data;
  const supported = !!task && !SKIP.includes(task);
  const ready = supported && !!saved && (isConfigured('classification', saved) || isConfigured('regression', saved));
  const data = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'impact', ''],
    queryFn: () => runsApi.trialImpact(runId, trialId),
    enabled: ready,
    staleTime: 5 * 60_000,
    retry: false,
  });
  const money = useMoney(saved?.currency ?? 'USD');
  const text = useMemo(() => {
    const d = data.data;
    if (!d || !saved || !isConfigured(d.kind, saved)) return null;
    if (d.classification) {
      const r = classificationImpact(d.classification, classificationInputs(saved));
      return r ? { value: r.best.net, low: r.range.low, high: r.range.high } : null;
    }
    if (d.errors) {
      const r = errorImpact(d.errors.model, d.errors.baseline, errorInputs(saved));
      return r ? { value: r.saving, low: r.savingRange.low, high: r.savingRange.high } : null;
    }
    return null;
  }, [data.data, saved]);
  if (!text || !data.data) return null;
  return (
    <p className="mt-2 text-[12.5px] text-ink-700 dark:text-ink-200" data-testid="impact-line">
      <span className="font-medium">{t('impact.line.label')}</span>{' '}
      <span className="font-mono tabular-nums">{money(text.value)}</span>{' '}
      <span className="text-ink-500 dark:text-ink-400">
        {t('impact.line.range', { low: money(text.low), high: money(text.high), rows: formatInteger(data.data.rows_scored) })}
      </span>
    </p>
  );
}
