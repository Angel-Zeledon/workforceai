/** "Training data" banner of a run: sample vs all rows, plus "Refit on all rows" per trial. */

import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { scaleApi, scaleKeys } from '@/api/scale';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import { strategyLabel } from './scale.helpers';

export function RunScaleBanner({
  runId,
  bestTrial,
  canEdit,
}: {
  runId: string;
  /** The trial to refit (the best one): id and algorithm id. */
  bestTrial?: { id: string; model_id: string } | null;
  canEdit: boolean;
}) {
  const { t } = useTranslation('data');
  const info = useQuery({ queryKey: scaleKeys.run(runId), queryFn: () => scaleApi.run(runId), retry: false });
  const refit = useMutation({ mutationFn: (trialId: string) => scaleApi.fullFit(runId, trialId) });
  if (!info.data?.large_data || !info.data.sample) return null;
  const s = info.data.sample;
  const supported = info.data.full_data_models?.find((m) => m.model_id === bestTrial?.model_id);
  return (
    <Card>
      <div className="space-y-2 text-sm text-ink-700 dark:text-ink-200">
        <p className="font-medium">
          {t('scale.trainedOn', {
            sample: formatInteger(s.sample_rows),
            total: formatInteger(s.total_rows),
            strategy: strategyLabel(t, s.strategy),
          })}
        </p>
        {bestTrial ? (
          supported ? (
            <div className="flex flex-wrap items-center gap-3">
              {canEdit ? (
                <Button disabled={refit.isPending || refit.isSuccess || !supported.available} onClick={() => refit.mutate(bestTrial.id)}>
                  {t('scale.refit')}
                </Button>
              ) : null}
              <WithHelp id="data.scaleFullRefit">{t('scale.refitHint')}</WithHelp>
              {!supported.available ? <span>{t('scale.needsDask')}</span> : null}
              {refit.isSuccess ? <span role="status">{t('scale.refitQueued')}</span> : null}
            </div>
          ) : (
            <p className="text-ink-500 dark:text-ink-400">{t('scale.sampleOnly')}</p>
          )
        ) : null}
        {refit.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(refit.error)}
          </p>
        ) : null}
      </div>
    </Card>
  );
}
