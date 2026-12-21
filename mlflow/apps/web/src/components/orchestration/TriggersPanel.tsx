import { numberFrom } from '@/lib/numberText';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { orchestrationApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { TRIGGER_KINDS, type OrchTrigger, type TriggerKind } from '@/api/orchestrationTypes';
import { formatDateTime } from '@/i18n/format';
import { usePt } from './usePt';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

/** The `config` object a trigger kind needs, from the form's fields. */
// eslint-disable-next-line react-refresh/only-export-components
export function buildTriggerConfig(
  kind: TriggerKind,
  f: {
    cron: string;
    intervalMinutes: string;
    dataSourceId: string;
    deploymentId: string;
    repoId: string;
    branches: string;
    ruleId?: string;
  },
): Record<string, unknown> {
  switch (kind) {
    case 'schedule': {
      if (f.cron.trim()) return { cron: f.cron.trim() };
      const m = numberFrom(f.intervalMinutes);
      // Empty, zero or unreadable: no interval, so the form cannot be sent.
      return m !== null && m > 0 ? { interval_seconds: Math.max(1, Math.round(m * 60)) } : {};
    }
    case 'data_arrival':
      return { data_source_id: f.dataSourceId.trim() };
    case 'drift_alert':
      return f.deploymentId.trim() ? { deployment_id: f.deploymentId.trim() } : {};
    case 'slo_breach':
      return f.deploymentId.trim() ? { deployment_id: f.deploymentId.trim() } : {};
    case 'monitor_alert': {
      const out: Record<string, unknown> = {};
      if (f.deploymentId.trim()) out.deployment_id = f.deploymentId.trim();
      if (f.ruleId?.trim()) out.rule_id = f.ruleId.trim();
      return out;
    }
    case 'git_push':
      return {
        repo_id: f.repoId.trim(),
        branches: f.branches
          .split(',')
          .map((b) => b.trim())
          .filter(Boolean),
      };
    default:
      return {};
  }
}

// eslint-disable-next-line react-refresh/only-export-components
export function triggerFormValid(kind: TriggerKind, config: Record<string, unknown>): boolean {
  if (kind === 'schedule') return !!config.cron || !!config.interval_seconds;
  if (kind === 'data_arrival') return !!config.data_source_id;
  if (kind === 'git_push') return !!config.repo_id;
  return true;
}

export function TriggersPanel({ pipelineId, canWrite }: { pipelineId: string; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = usePt();
  const qc = useQueryClient();
  const key = ['orch-triggers', pipelineId];
  const list = useQuery({ queryKey: key, queryFn: () => orchestrationApi.triggers(pipelineId) });
  const [kind, setKind] = useState<TriggerKind>('schedule');
  const [form, setForm] = useState({ cron: '', intervalMinutes: '60', dataSourceId: '', deploymentId: '', repoId: '', branches: 'main', ruleId: '' });
  const [secret, setSecret] = useState<{ id: string; secret: string; hook_url: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reveal = (tr: OrchTrigger) => {
    if (tr.secret) setSecret({ id: tr.id, secret: tr.secret, hook_url: tr.hook_url ?? null });
  };
  const create = useMutation({
    mutationFn: () => orchestrationApi.createTrigger(pipelineId, { kind, config: buildTriggerConfig(kind, form) }),
    onSuccess: (tr) => {
      setError(null);
      reveal(tr);
      void qc.invalidateQueries({ queryKey: key });
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const toggle = useMutation({
    mutationFn: (tr: OrchTrigger) => orchestrationApi.patchTrigger(tr.id, { enabled: !tr.enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (e) => setError(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => orchestrationApi.removeTrigger(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (e) => setError(errorMessage(e)),
  });
  const rotate = useMutation({
    mutationFn: (id: string) => orchestrationApi.rotateSecret(id),
    onSuccess: (tr) => {
      reveal(tr);
      void qc.invalidateQueries({ queryKey: key });
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const config = buildTriggerConfig(kind, form);
  const valid = triggerFormValid(kind, config);
  const hasSecret = kind === 'webhook' || kind === 'git_push';
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  return (
    <>
      {dialog}
    <div className="space-y-4">
      {secret && (
        <div role="status" className="card space-y-1 border-warn-500">
          <p className="m-0 font-semibold">{t('pipelines.triggers.secretOnce')}</p>
          <code className="block break-all" data-testid="trigger-secret">{secret.secret}</code>
          {secret.hook_url && (
            <p className="m-0 small">
              {t('pipelines.triggers.hookUrl')}: <code className="break-all">{secret.hook_url}</code>
            </p>
          )}
          <button type="button" className="btn-secondary" onClick={() => setSecret(null)}>
            {t('pipelines.triggers.dismiss')}
          </button>
        </div>
      )}
      {error && <p role="alert" className="text-danger-600">{error}</p>}
      {list.isLoading && <p className="muted">{t('pipelines.loading')}</p>}
      {list.error && <ErrorBanner error={list.error} />}
      {(list.data?.items ?? []).length === 0 && !list.isLoading && <p className="muted">{t('pipelines.triggers.empty')}</p>}
      <ul className="m-0 list-none space-y-2 p-0">
        {(list.data?.items ?? []).map((tr) => (
          <li key={tr.id} className="card flex flex-wrap items-center gap-3">
            <strong>{t(`pipelines.triggerKinds.${tr.kind}`)}</strong>
            <code className="small break-all">{JSON.stringify(tr.config)}</code>
            <span className="muted small">
              {tr.last_fired_at ? t('pipelines.triggers.lastFired', { when: formatDateTime(tr.last_fired_at) }) : t('pipelines.triggers.neverFired')}
            </span>
            <span className="flex-1" />
            {canWrite && (
              <>
                <span className="inline-flex items-center gap-1">
                  <label className="flex items-center gap-1 small">
                    <input type="checkbox" checked={tr.enabled} onChange={() => toggle.mutate(tr)} />
                    {t('pipelines.triggers.enabled')}
                  </label>
                  <HelpTip id="studio.orchTriggerEnabled" />
                </span>
                {(tr.kind === 'webhook' || tr.kind === 'git_push') && (
                  <button type="button" className="btn-secondary" onClick={() => rotate.mutate(tr.id)}>
                    {t('pipelines.triggers.rotate')}
                  </button>
                )}
                <button type="button" className="btn-secondary text-danger-600" onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate(tr.id) })}>
                  {t('pipelines.triggers.remove')}
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      {canWrite && (
        <form
          className="card space-y-3"
          aria-label={t('pipelines.triggers.new')}
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) create.mutate();
          }}
        >
          <h3 className="m-0 text-base font-semibold">
            <WithHelp id="studio.orchTrigger">{t('pipelines.triggers.new')}</WithHelp>
          </h3>
<HelpLabel help="studio.orchTriggerKind" label={<span className="muted small">{t('pipelines.triggers.kind')}</span>} className="field flex flex-col">
            <select className="input" value={kind} onChange={(e) => setKind(e.target.value as TriggerKind)}>
              {TRIGGER_KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`pipelines.triggerKinds.${k}`)}
                </option>
              ))}
            </select>
          </HelpLabel>
          <p className="muted small m-0">{t(`pipelines.triggerHelp.${kind}`)}</p>
          {kind === 'schedule' && (
            <div className="grid grid-cols-2 gap-2">
<HelpLabel help="studio.orchCron" label={<span className="muted small">{t('pipelines.triggers.cron')}</span>} className="field flex flex-col">
                <input className="input font-mono" placeholder="0 6 * * 1" value={form.cron} onChange={set('cron')} />
              </HelpLabel>
<HelpLabel help="studio.orchEveryMinutes" label={<span className="muted small">{t('pipelines.triggers.everyMinutes')}</span>} className="field flex flex-col">
                <input className="input" type="number" min={1} value={form.intervalMinutes} disabled={!!form.cron.trim()} onChange={set('intervalMinutes')} />
              </HelpLabel>
            </div>
          )}
          {kind === 'data_arrival' && (
<HelpLabel help="studio.orchTriggerSource" label={<span className="muted small">{t('pipelines.triggers.dataSourceId')}</span>} className="field flex flex-col">
              <input className="input" value={form.dataSourceId} onChange={set('dataSourceId')} />
            </HelpLabel>
          )}
          {(kind === 'drift_alert' || kind === 'monitor_alert' || kind === 'slo_breach') && (
<HelpLabel help="studio.orchTriggerDeployment" label={<span className="muted small">{t('pipelines.triggers.deploymentIdOptional')}</span>} className="field flex flex-col">
              <input className="input" value={form.deploymentId} onChange={set('deploymentId')} />
            </HelpLabel>
          )}
          {kind === 'monitor_alert' && (
            <HelpLabel
              help="studio.orchTriggerRule"
              label={<span className="muted small">{t('pipelines.triggers.ruleIdOptional')}</span>}
              className="field flex flex-col"
            >
              <input className="input" value={form.ruleId} onChange={set('ruleId')} />
            </HelpLabel>
          )}
          {kind === 'git_push' && (
            <div className="grid grid-cols-2 gap-2">
<HelpLabel help="studio.orchTriggerRepo" label={<span className="muted small">{t('pipelines.triggers.repoId')}</span>} className="field flex flex-col">
                <input className="input" value={form.repoId} onChange={set('repoId')} />
              </HelpLabel>
<HelpLabel help="studio.orchTriggerBranches" label={<span className="muted small">{t('pipelines.triggers.branches')}</span>} className="field flex flex-col">
                <input className="input" value={form.branches} onChange={set('branches')} />
              </HelpLabel>
            </div>
          )}
          {hasSecret && <p className="muted small m-0">{t('pipelines.triggers.secretNote')}</p>}
          <button type="submit" className="btn-primary" disabled={!valid || create.isPending}>
            {t('pipelines.triggers.create')}
          </button>
        </form>
      )}
    </div>
    </>
  );
}
