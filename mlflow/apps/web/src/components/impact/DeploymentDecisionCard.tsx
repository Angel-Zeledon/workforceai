/**
 * Opt a deployment in to its action rule: a yes/no `decision` next to each probability, at the
 * threshold saved for its model, in every output. Says when a model change recalculated it.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle } from 'lucide-react';
import { decisionApi } from '@/api/decision';
import { errorMessage } from '@/api/errors';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatDate, formatNumber } from '@/i18n/format';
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
  const rule = deployment.decision_rule;
  // Nothing to offer for a model that is not a yes/no model with a saved decision,
  // unless a rule is waiting for review after a model change.
  if (!rule?.needs_review && (!runId || !trialId || saved.isError || saved.isPending)) return null;
  const on = !!rule && !rule.needs_review;
  const th = (v: number) => formatNumber(v, { maximumFractionDigits: 4 });
  const when = rule?.recalibrated_at ? formatDate(rule.recalibrated_at) : '';
  return (
    <Card
      header={
        <>
          {t('detail.decision.title')}
          <HelpTip id="deploy.decisionRule" />
        </>
      }
    >
      {rule?.needs_review ? (
        <p
          role="status"
          className="mb-2 flex items-start gap-2 rounded-lg bg-warn-50 px-3 py-2 text-[13px] text-warn-700 dark:bg-warn-500/15 dark:text-warn-500"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {t('detail.decision.needsReview', { date: when })}
        </p>
      ) : rule?.recalibrated_at ? (
        <p role="status" className="mb-2 text-[12px] text-ink-600 dark:text-ink-300">
          {rule.status === 'saved'
            ? t('detail.decision.usedSaved', { date: when, after: th(rule.threshold) })
            : t('detail.decision.recalculated', {
                date: when,
                before: rule.previous_threshold == null ? '-' : th(rule.previous_threshold),
                after: th(rule.threshold),
                how: t(rule.mode === 'share' ? 'detail.decision.howShare' : 'detail.decision.howRecommended'),
              })}
        </p>
      ) : null}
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
          <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('detail.decision.everywhere')}</p>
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
