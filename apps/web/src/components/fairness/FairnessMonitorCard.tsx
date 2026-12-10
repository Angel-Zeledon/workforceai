/**
 * Fairness over time: a scheduled check of the recent decisions of the deployment
 * that serves this model. Re-uses the choices made in the panel above.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { deploymentsApi, fairnessMonitorApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import type { FairnessMonitorRequest } from './fairnessDecisionTypes';

type Draft = Omit<FairnessMonitorRequest, 'enabled' | 'interval_seconds'> | null;

const DAY = 86400;

export function FairnessMonitorCard({
  workspaceId,
  trialId,
  draft,
}: {
  workspaceId: string | null;
  trialId: string;
  draft: Draft;
}) {
  const { t } = useTranslation('runs');
  const text = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const { isAdmin } = useWorkspaceAccess(workspaceId);
  const deployments = useQuery({
    queryKey: ['deployments', workspaceId],
    queryFn: () => deploymentsApi.list(workspaceId!),
    enabled: !!workspaceId,
    retry: false,
  });
  const dep = (deployments.data ?? []).find((d) => d.trial_id === trialId && d.status === 'active');
  const key = ['fairness-monitor', dep?.id];
  const monitor = useQuery({
    queryKey: key,
    queryFn: () => fairnessMonitorApi.get(dep!.id),
    enabled: !!dep,
    retry: false,
  });
  const save = useMutation({
    mutationFn: (enabled: boolean) =>
      fairnessMonitorApi.put(dep!.id, { ...draft!, enabled, interval_seconds: DAY }),
    onSuccess: (m) => qc.setQueryData(key, m),
  });
  const check = useMutation({
    mutationFn: () => fairnessMonitorApi.check(dep!.id),
    onSettled: () => void qc.invalidateQueries({ queryKey: key }),
  });

  const m = monitor.data;
  const last = m?.latest_check ?? null;
  return (
    <Card
      header={
        <>
          <CalendarClock className="h-4 w-4 text-ink-500" aria-hidden />
          {t('fairnessDecision.monitor.title')}
          <HelpTip id="runs.fairnessMonitor" />
        </>
      }
    >
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('fairnessDecision.monitor.lead')}</p>
      {!dep && !deployments.isPending && (
        <p className="mt-2 text-sm text-ink-500">{t('fairnessDecision.monitor.noDeployment')}</p>
      )}
      {dep && m && (
        <div className="mt-3 space-y-2 text-sm">
          {!m.has_decision_rule && <p className="text-ink-500">{t('fairnessDecision.monitor.needsDecision')}</p>}
          <p>
            <span className="pill-neutral">
              {m.enabled ? t('fairnessDecision.monitor.enabled') : t('fairnessDecision.monitor.disabled')}
            </span>{' '}
            {last
              ? t('fairnessDecision.monitor.lastCheck', {
                  date: formatDateTime(last.created_at),
                  status: text(`fairnessDecision.status.${last.status}`),
                })
              : t('fairnessDecision.monitor.never')}
            {last && last.flags.length > 0 && (
              <span className="ml-2">{t('fairnessDecision.monitor.flagsNow', { count: last.flags.length })}</span>
            )}
          </p>
          {m.last_status === 'skipped' && m.last_error && (
            <p className="text-xs text-ink-500">{t('fairnessDecision.monitor.skipped', { reason: m.last_error })}</p>
          )}
          {isAdmin && (
            <div className="flex flex-wrap items-center gap-2">
              <Button disabled={!draft || save.isPending} onClick={() => save.mutate(true)}>
                {save.isPending ? t('fairnessDecision.monitor.saving') : t('fairnessDecision.monitor.save')}
              </Button>
              {m.enabled && (
                <Button disabled={save.isPending} onClick={() => save.mutate(false)}>
                  {t('fairnessDecision.monitor.turnOff')}
                </Button>
              )}
              <Button disabled={!m.enabled || check.isPending} onClick={() => check.mutate()}>
                {check.isPending ? t('fairnessDecision.monitor.checking') : t('fairnessDecision.monitor.checkNow')}
              </Button>
              {!draft && <span className="text-xs text-ink-500">{t('fairnessDecision.monitor.needTestOnly')}</span>}
            </div>
          )}
          {(save.error || check.error) && (
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">
              {errorMessage(save.error ?? check.error)}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
