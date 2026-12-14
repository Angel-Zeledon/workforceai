/**
 * Add a trained model as a challenger of a live deployment in one step: the
 * model is saved to the registry when it is not yet, then runs next to the
 * live one (a silent copy, or a share of the requests).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Swords } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { automlApi } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { deploymentsApi } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';

export interface ChallengerDialogProps {
  runId: string;
  trialId: string;
  workspaceId: string;
  onClose: () => void;
}

export function ChallengerDialog({ runId, trialId, workspaceId, onClose }: ChallengerDialogProps) {
  const { t } = useTranslation('automl');
  const qc = useQueryClient();
  const depId = useId();
  const modeId = useId();
  const pctId = useId();
  const deployments = useQuery({
    queryKey: ['deployments', workspaceId],
    queryFn: () => deploymentsApi.list(workspaceId),
  });
  const [deployment, setDeployment] = useState('');
  const [mode, setMode] = useState<'shadow' | 'split'>('shadow');
  const [pct, setPct] = useState('10');
  const live = (deployments.data ?? []).filter((d) => d.status === 'active');
  const percent = Number(pct);
  const pctOk = mode === 'shadow' || (Number.isInteger(percent) && percent >= 1 && percent <= 100);
  const add = useMutation({
    mutationFn: () =>
      automlApi.challenger(runId, trialId, {
        deployment_id: deployment,
        mode,
        ...(mode === 'split' ? { split_percent: percent } : {}),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['deployments'] });
      void qc.invalidateQueries({ queryKey: ['runs'] });
    },
  });
  const done = add.data;
  return (
    <Dialog
      open
      onClose={onClose}
      title={
        <span className="inline-flex items-center gap-1.5">
          <Swords className="h-4 w-4" aria-hidden />
          {t('challenger.title')}
          <HelpTip id={'automl.challenger' as HelpId} />
        </span>
      }
      description={t('challenger.description')}
      footer={
        done ? (
          <Button variant="primary" onClick={onClose}>
            {t('challenger.close')}
          </Button>
        ) : (
          <>
            <Button onClick={onClose}>{t('challenger.cancel')}</Button>
            <Button variant="primary" disabled={!deployment || !pctOk || add.isPending} onClick={() => add.mutate()}>
              {add.isPending ? t('challenger.adding') : t('challenger.add')}
            </Button>
          </>
        )
      }
    >
      {done ? (
        <p role="status" className="text-[13px] text-ink-800 dark:text-ink-100">
          {t(done.promoted ? 'challenger.donePromoted' : 'challenger.done')}{' '}
          <Link to={`/deployments/${deployment}`} className="text-accent-700 underline dark:text-accent-400">
            {t('challenger.openDeployment')}
          </Link>
        </p>
      ) : (
        <div className="space-y-3 text-[13px]">
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-1">
              <label htmlFor={depId} className="font-medium">
              {t('challenger.deployment')}
            </label>
              <HelpTip id="deploy.deployment" />
            </div>
            <Select
              id={depId}
              value={deployment}
              onChange={setDeployment}
              options={[
                { value: '', label: t('challenger.pick') },
                ...live.map((d) => ({ value: d.id, label: d.endpoint_slug })),
              ]}
            />
            {deployments.data && live.length === 0 && (
              <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('challenger.none')}</p>
            )}
          </div>
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-1">
              <label htmlFor={modeId} className="font-medium">
              {t('challenger.mode')}
            </label>
              <HelpTip id="deploy.splitMode" />
            </div>
            <Select
              id={modeId}
              value={mode}
              onChange={(v) => setMode(v as 'shadow' | 'split')}
              options={[
                { value: 'shadow', label: t('challenger.shadow') },
                { value: 'split', label: t('challenger.split') },
              ]}
            />
          </div>
          {mode === 'split' && (
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1">
                <label htmlFor={pctId} className="font-medium">
                {t('challenger.percent')}
              </label>
                <HelpTip id="deploy.chPercent" />
              </div>
              <input
                id={pctId}
                inputMode="numeric"
                value={pct}
                onChange={(e) => setPct(e.target.value)}
                aria-invalid={!pctOk || undefined}
                className="w-24 rounded-lg border border-ink-200 bg-white px-2 py-1 dark:border-ink-700 dark:bg-ink-900"
              />
            </div>
          )}
          {add.error && (
            <p role="alert" className="text-danger-700 dark:text-danger-400">
              {errorMessage(add.error)}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}
