/** Opt a deployment in to a yes/no `decision` next to each probability, at the threshold saved for its model. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { decisionApi } from '@/api/decision';
import { errorMessage } from '@/api/errors';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatNumber } from '@/i18n/format';
import type { Deployment } from '@/api/types';

export function DeploymentDecisionCard({ deployment, canWrite }: { deployment: Deployment; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const { id, run_id: runId, trial_id: trialId } = deployment;
  const saved = useQuery({
    queryKey: ['runs', runId, 'trials', trialId, 'decision'],
    queryFn: () => decisionApi.get(runId!, trialId!),
    enabled: !!runId && !!trialId,
    retry: false,
    staleTime: 60_000,
  });
  const toggle = useMutation({
    mutationFn: (enabled: boolean) => decisionApi.setDeployment(id, enabled),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['deployments', id] }),
  });
  // Nothing to offer for a model that is not a yes/no model with a saved decision.
  if (!runId || !trialId || saved.isError || saved.isPending) return null;
  const rule = deployment.decision_rule;
  const on = !!rule;
  const th = (v: number) => formatNumber(v, { maximumFractionDigits: 4 });
  return (
    <Card
      header={
        <>
          {t('detail.decision.title')}
          <HelpTip id="deploy.decisionRule" />
        </>
      }
    >
      {saved.data?.saved ? (
        <div className="space-y-2 text-[13px] text-ink-700 dark:text-ink-200">
          <div className="flex items-center gap-3">
            <Switch
              checked={on}
              disabled={!canWrite || toggle.isPending}
              aria-label={t('detail.decision.switch')}
              onChange={(v) => toggle.mutate(v)}
            />
            <span>{on ? t('detail.decision.on', { threshold: th(rule!.threshold) }) : t('detail.decision.off')}</span>
          </div>
          <p className="text-[12px] text-ink-500 dark:text-ink-400">
            {t('detail.decision.saved', { threshold: th(saved.data.threshold ?? 0) })}
          </p>
          {toggle.isError ? (
            <p role="alert" className="text-danger-600 dark:text-danger-400">
              {errorMessage(toggle.error)}
            </p>
          ) : null}
        </div>
      ) : (
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('detail.decision.none')}</p>
      )}
    </Card>
  );
}
