/** "On breach, run this pipeline": monitoring alerts and SLO breaches wired to pipedag runs. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Trash2, Zap } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { orchestrationApi } from '@/api/endpoints';
import { fleetApi } from '@/api/fleet';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';
import { HINT, INPUT } from './fleetUi';

export function WorkflowsCard({ wsId, deploymentId, canWrite }: { wsId: string; deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['fleet-workflows', deploymentId] as const;
  const list = useQuery({ queryKey: key, queryFn: () => fleetApi.workflows(deploymentId) });
  const pipelines = useQuery({
    queryKey: ['orch-pipelines-pick', wsId],
    queryFn: () => orchestrationApi.list(wsId, { limit: 100 }),
    enabled: canWrite,
  });
  const [pipeline, setPipeline] = useState('');
  const [event, setEvent] = useState<'slo_breach' | 'monitor_alert'>('slo_breach');
  const [minutes, setMinutes] = useState('60');
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['fleet', wsId] });
  };
  const add = useMutation({
    mutationFn: () =>
      orchestrationApi.createTrigger(pipeline, {
        kind: event,
        config: { deployment_id: deploymentId },
        min_interval_seconds: Math.max(0, Math.round((Number(minutes) || 0) * 60)),
      }),
    onSuccess: () => {
      setPipeline('');
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => orchestrationApi.patchTrigger(v.id, { enabled: v.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => orchestrationApi.removeTrigger(id), onSuccess: refresh });
  const items = list.data?.items ?? [];
  const err = add.error ?? toggle.error ?? remove.error ?? list.error;

  return (
    <section className="space-y-2" aria-label={t('fleet.workflows.title')}>
      <h4 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
        <Zap size={14} aria-hidden className="text-ink-500" />
        <WithHelp id="deploy.breachWorkflow">{t('fleet.workflows.title')}</WithHelp>
      </h4>
      {list.data && items.length === 0 && <p className={HINT}>{t('fleet.workflows.empty')}</p>}
      <ul className="space-y-1.5">
        {items.map((w) => (
          <li key={w.trigger_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
            <span className="font-medium">{t(`fleet.workflows.on.${w.kind}`)}</span>
            <span aria-hidden>{'->'}</span>
            <Link to={`/workspaces/${wsId}/orchestration/${w.pipeline_id}`} className="text-accent-700 hover:underline dark:text-accent-400">
              {w.pipeline ?? w.pipeline_id}
            </Link>
            {w.scope === 'workspace' && <span className={HINT}>{t('fleet.workflows.anyEndpoint')}</span>}
            {!w.enabled && <StatusChip tone="neutral">{t('fleet.workflows.off')}</StatusChip>}
            {w.last_fired_at && (
              <span className={HINT}>
                {t('fleet.workflows.last', { status: w.last_status ?? '-', date: formatDateTime(w.last_fired_at) })}
              </span>
            )}
            {canWrite && (
              <span className="ml-auto flex gap-1">
                <Button variant="ghost" disabled={toggle.isPending} onClick={() => toggle.mutate({ id: w.trigger_id, enabled: !w.enabled })}>
                  {w.enabled ? t('fleet.workflows.disable') : t('fleet.workflows.enable')}
                </Button>
                <Button
                  variant="ghost"
                  icon={Trash2}
                  aria-label={t('fleet.workflows.remove')}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(w.trigger_id)}
                />
              </span>
            )}
          </li>
        ))}
      </ul>
      {canWrite && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <HelpLabel htmlFor={`wf-event-${deploymentId}`} help="deploy.breachWorkflow">
              {t('fleet.workflows.fieldEvent')}
            </HelpLabel>
            <Select
              id={`wf-event-${deploymentId}`}
              className="w-48"
              value={event}
              onChange={(v) => setEvent(v as 'slo_breach' | 'monitor_alert')}
              options={[
                { value: 'slo_breach', label: t('fleet.workflows.on.slo_breach') },
                { value: 'monitor_alert', label: t('fleet.workflows.on.monitor_alert') },
              ]}
            />
          </div>
          <div className="space-y-1">
            <HelpLabel htmlFor={`wf-pipe-${deploymentId}`} help="deploy.breachPipeline">
              {t('fleet.workflows.fieldPipeline')}
            </HelpLabel>
            <Select
              id={`wf-pipe-${deploymentId}`}
              className="w-56"
              value={pipeline}
              onChange={setPipeline}
              options={[
                { value: '', label: t('fleet.workflows.pickPipeline') },
                ...(pipelines.data?.items ?? []).map((p) => ({ value: p.id, label: p.name })),
              ]}
            />
          </div>
          <div className="space-y-1">
            <HelpLabel htmlFor={`wf-cool-${deploymentId}`} help="deploy.breachCooldown">
              {t('fleet.workflows.fieldCooldown')}
            </HelpLabel>
            <input
              id={`wf-cool-${deploymentId}`}
              type="number"
              min={0}
              max={1440}
              className={`${INPUT} sm:w-28`}
              value={minutes}
              onChange={(e) => setMinutes(e.target.value)}
            />
          </div>
          <Button variant="primary" disabled={!pipeline || add.isPending} onClick={() => add.mutate()}>
            {t('fleet.workflows.add')}
          </Button>
        </div>
      )}
      {err && (
        <p role="alert" className="error">
          {errorMessage(err)}
        </p>
      )}
    </section>
  );
}
