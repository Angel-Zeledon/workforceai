/** The platform autoscaler of one pool-hosted serving runtime: opt-in switch, idle time, last decision. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Gauge } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { fleetApi, type AutoscaleUpdate } from '@/api/fleet';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime } from '@/i18n/format';
import { HINT, NUM_INPUT, numOrNull } from './fleetUi';

export function AutoscaleCard({ wsId, runtimeId, isAdmin }: { wsId: string; runtimeId: string; isAdmin: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['fleet-autoscale', runtimeId] as const;
  const q = useQuery({ queryKey: key, queryFn: () => fleetApi.autoscale(runtimeId), retry: false });
  const p = q.data;
  const [idle, setIdle] = useState<string | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (body: AutoscaleUpdate) => fleetApi.setAutoscale(runtimeId, body),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setIdle(null);
      setDown(null);
    },
  });
  const step = useMutation({
    mutationFn: () => fleetApi.reconcile(runtimeId),
    onSuccess: (r) => qc.setQueryData(key, r.policy),
  });

  if (q.isLoading) return <p className={HINT}>{t('states.loading', { ns: 'common' })}</p>;
  if (q.error || !p) return q.error ? <p className="error">{errorMessage(q.error)}</p> : null;

  const idleN = numOrNull(idle ?? String(Math.round(p.idle_seconds / 60)));
  const downN = numOrNull(down ?? String(Math.round(p.scale_down_cooldown_seconds / 60)));
  const dirty = idle != null || down != null;
  const canEdit = isAdmin && p.on_pool;
  return (
    <section className="space-y-2" aria-label={t('fleet.autoscale.title')} data-testid="autoscale-card">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
          <Gauge size={14} aria-hidden className="text-ink-500" />
          <WithHelp id="deploy.fleetAutoscaler">{t('fleet.autoscale.title')}</WithHelp>
        </h4>
        <StatusChip tone={p.active ? 'success' : 'neutral'}>
          {p.active ? t('fleet.autoscale.active') : t('fleet.autoscale.inactive')}
        </StatusChip>
        <Switch
          checked={p.enabled}
          disabled={!canEdit || save.isPending}
          aria-label={t('fleet.autoscale.switch')}
          onChange={(v) => save.mutate({ enabled: v })}
        />
      </div>
      {!p.operator_enabled && <p className={HINT}>{t('fleet.autoscale.operatorOff')}</p>}
      {!p.on_pool && <p className={HINT}>{t('fleet.autoscale.needsPool')}</p>}
      <p className={HINT}>
        {t('fleet.autoscale.summary', {
          metric: (t as unknown as (k: string, o?: Record<string, unknown>) => string)(`serving.runtimes.metric.${p.metric}`),
          target: p.target ?? '-',
          min: p.min_replicas,
          max: p.max_replicas,
        })}
        {p.scale_to_zero ? ` · ${t('serving.runtimes.scalesToZero')}` : ''}
      </p>
      {p.metric === 'cpu' && <p className={HINT}>{t('fleet.autoscale.cpuNote')}</p>}
      {canEdit && p.scale_to_zero && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <HelpLabel htmlFor={`as-idle-${runtimeId}`} help="deploy.fleetIdle">
              {t('fleet.autoscale.idleMinutes')}
            </HelpLabel>
            <input id={`as-idle-${runtimeId}`} type="number" min={1} className={NUM_INPUT} value={idle ?? String(Math.round(p.idle_seconds / 60))} onChange={(e) => setIdle(e.target.value)} />
          </div>
          <div className="space-y-1">
            <HelpLabel htmlFor={`as-down-${runtimeId}`} help="deploy.fleetCooldown">
              {t('fleet.autoscale.downMinutes')}
            </HelpLabel>
            <input id={`as-down-${runtimeId}`} type="number" min={1} className={NUM_INPUT} value={down ?? String(Math.round(p.scale_down_cooldown_seconds / 60))} onChange={(e) => setDown(e.target.value)} />
          </div>
          <Button
            variant="primary"
            disabled={!dirty || save.isPending || idleN == null || downN == null || idleN < 1 || downN < 1}
            onClick={() =>
              save.mutate({ idle_seconds: Math.round((idleN ?? 10) * 60), scale_down_cooldown_seconds: Math.round((downN ?? 5) * 60) })
            }
          >
            {t('fleet.autoscale.save')}
          </Button>
        </div>
      )}
      {p.current_replicas != null && (
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('fleet.autoscale.now', { count: p.current_replicas, rps: p.last_rps ?? 0 })}
          {p.last_decision
            ? ` · ${t('fleet.autoscale.last', { reason: t(`fleet.autoscale.reason.${p.last_decision.reason}`, { defaultValue: p.last_decision.reason }), date: formatDateTime(p.last_decision.at) })}`
            : ''}
        </p>
      )}
      {p.last_error && <p className="error">{p.last_error}</p>}
      {p.warning && <p className={HINT}>{t('fleet.autoscale.warning', { code: p.warning })}</p>}
      {canEdit && p.active && (
        <Button disabled={step.isPending} onClick={() => step.mutate()}>
          {t('fleet.autoscale.reconcile')}
        </Button>
      )}
      {(save.error || step.error) && <PlanLimitNotice error={save.error ?? step.error} workspaceId={wsId} />}
    </section>
  );
}
