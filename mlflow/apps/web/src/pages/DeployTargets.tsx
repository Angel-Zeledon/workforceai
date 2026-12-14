/**
 * Workspace settings > Compute > Deploy targets: the Kubernetes clusters and
 * cloud accounts (SageMaker, Azure ML, Vertex AI, Cloud Run) the customer runs
 * models on. Credentials are sealed server-side and never shown again.
 */
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Cloud, Plug, Plus, Rocket, Stethoscope, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { deployTargetsApi } from '@/api/endpoints';
import type {
  DeployTarget,
  DeployTargetCreateBody,
  DeployTargetKind,
  DeployTargetList,
  DeployTargetTestResult,
} from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { StatusChip } from '@/components/deploy/StatusChip';
import { GpuPools } from '@/components/targets/GpuPools';
import { DeployDialog, TargetModels } from '@/components/targets/TargetDeployments';
import { CONN_FIELDS, TARGET_KINDS, missingFields, targetTone } from '@/components/targets/targetUi';
import { INPUT, HINT, LABEL } from '@/components/serving/servingUi';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { settingsPath } from '@/nav/settingsSections';

export function DeployTargets() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const { isAdmin } = useWorkspaceAccess(wsId);
  const key = ['deploy-targets', wsId] as const;
  const list = useQuery({
    queryKey: key,
    queryFn: () => deployTargetsApi.list(wsId),
    enabled: !!wsId,
    refetchInterval: (q) => (q.state.status === 'error' ? false : 30_000),
  });
  const [connecting, setConnecting] = useState(false);
  const [removing, setRemoving] = useState<DeployTarget | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const remove = useMutation({
    mutationFn: (id: string) => deployTargetsApi.remove(id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });

  const data = list.data;
  const cap = data?.limits.max_deploy_targets ?? null;
  const full = data != null && cap != null && data.limits.targets >= cap;

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="deploy.deployTargets">{t('targets.title')}</WithHelp>
          </h2>
          <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('targets.subtitle')}</p>
        </div>
        {isAdmin && (
          <Button variant="primary" icon={Plus} disabled={full} onClick={() => setConnecting(true)}>
            {t('targets.add')}
          </Button>
        )}
      </header>

      {data && (
        <p className="text-xs text-ink-600 dark:text-ink-300">
          {t('targets.limits', {
            targets: data.limits.targets,
            max: cap ?? '-',
            deployments: data.limits.deployments,
            maxDeployments: data.limits.max_target_deployments ?? '-',
            replicas: data.limits.max_target_replicas ?? '-',
          })}{' '}
          <Link to={settingsPath(wsId, 'usage')} className="text-accent-600 hover:underline dark:text-accent-400">
            {t('serving.limitsLink')}
          </Link>
        </p>
      )}

      <section aria-label={t('targets.listLabel')}>
        {list.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {list.error && <p className="error">{errorMessage(list.error)}</p>}
        {data && data.items.length === 0 && <div className="card text-sm text-ink-500">{t('targets.empty')}</div>}
        {data && data.items.length > 0 && (
          <ul className="space-y-3">
            {data.items.map((target) => (
              <TargetRow
                key={target.id}
                target={target}
                limits={data.limits}
                wsId={wsId}
                isAdmin={isAdmin}
                onRemove={() => {
                  remove.reset();
                  setRemoving(target);
                }}
                onChanged={refresh}
              />
            ))}
          </ul>
        )}
      </section>

      {connecting && data && (
        <ConnectDialog
          wsId={wsId}
          list={data}
          onClose={() => setConnecting(false)}
          onDone={() => {
            setConnecting(false);
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={t('targets.removeTitle')}
        body={t('targets.removeBody', { name: removing?.name ?? '' })}
        confirmLabel={t('targets.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => setRemoving(null)}
      />

      <GpuPools wsId={wsId} isAdmin={isAdmin} />
    </div>
  );
}

function TargetRow({
  target,
  limits,
  wsId,
  isAdmin,
  onRemove,
  onChanged,
}: {
  target: DeployTarget;
  limits: DeployTargetList['limits'];
  wsId: string;
  isAdmin: boolean;
  onRemove: () => void;
  onChanged: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [result, setResult] = useState<DeployTargetTestResult | null>(null);
  const [deploying, setDeploying] = useState(false);
  const test = useMutation({
    mutationFn: () => deployTargetsApi.test(target.id),
    onSuccess: (r) => {
      setResult(r);
      onChanged();
    },
  });
  const checked = target.checked_at
    ? t('targets.lastTest', { date: formatDateTime(target.checked_at) })
    : t('targets.neverTested');

  return (
    <li className="card space-y-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
          <Cloud size={14} aria-hidden className="text-ink-500" />
          {target.name}
        </span>
        <StatusChip tone="neutral" icon={null}>
          {t(`targets.kind.${target.kind}`)}
        </StatusChip>
        <StatusChip tone={targetTone(target.status)}>{t(`targets.status.${target.status}`, { defaultValue: target.status })}</StatusChip>
        <span className="text-xs text-ink-500">{t(`targets.credentials.${target.credentials}`)}</span>
      </div>
      <p className="text-xs text-ink-500">
        {checked}
        {target.status_detail ? ` · ${target.status_detail}` : ''}
      </p>
      {result && (
        <p role="status" className="text-xs text-ink-700 dark:text-ink-200">
          {result.ok
            ? t('targets.testOk', { identity: result.identity ?? '-' })
            : t('targets.testFailed', { detail: result.detail ?? result.code ?? '' })}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button icon={Stethoscope} disabled={test.isPending} onClick={() => test.mutate()}>
          {test.isPending ? t('targets.testing') : t('targets.test')}
        </Button>
        {isAdmin && (
          <>
            <Button icon={Rocket} onClick={() => setDeploying(true)}>
              {t('targets.deployModel')}
            </Button>
            <Button variant="ghost" icon={Trash2} onClick={onRemove}>
              {t('targets.remove')}
            </Button>
          </>
        )}
      </div>
      {test.error && <PlanLimitNotice error={test.error} workspaceId={wsId} />}
      <TargetModels target={target} limits={limits} wsId={wsId} isAdmin={isAdmin} />
      {deploying && (
        <DeployDialog
          target={target}
          limits={limits}
          wsId={wsId}
          onClose={() => setDeploying(false)}
          onDone={() => {
            setDeploying(false);
            onChanged();
          }}
        />
      )}
    </li>
  );
}

function ConnectDialog({
  wsId,
  list,
  onClose,
  onDone,
}: {
  wsId: string;
  list: DeployTargetList;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [name, setName] = useState('');
  const [kind, setKind] = useState<DeployTargetKind>('kubernetes');
  const [mode, setMode] = useState<'deployment' | 'kserve'>('deployment');
  const [values, setValues] = useState<Record<string, string>>({});
  const [ambient, setAmbient] = useState(false);
  const canAmbient = list.limits.ambient_credentials;
  const useAmbient = ambient && canAmbient;
  const missing = missingFields(kind, values, useAmbient);
  const valid = name.trim() !== '' && missing.length === 0;

  const save = useMutation({
    mutationFn: () => {
      const config: Record<string, unknown> = {};
      const creds: Record<string, string> = {};
      for (const f of CONN_FIELDS[kind]) {
        const v = (values[f.key] ?? '').trim();
        if (!v) continue;
        if (f.part === 'config') config[f.key] = v;
        else creds[f.key] = v;
      }
      if (kind === 'kubernetes') config.mode = mode;
      const body: DeployTargetCreateBody = {
        name: name.trim(),
        kind,
        config,
        credentials: useAmbient ? 'ambient' : creds,
      };
      return deployTargetsApi.create(wsId, body);
    },
    onSuccess: onDone,
  });

  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.connect.title')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" icon={Plug} disabled={!valid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t('targets.connect.saving') : t('targets.connect.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="dt-name" className={LABEL}>
            {t('targets.connect.name')}
          </label>
<HelpTip id="deploy.targetName" />
</span>
          <input id="dt-name" className={INPUT} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="dt-kind" className={LABEL}>
            {t('targets.connect.kind')}
          </label>
<HelpTip id="deploy.targetKind" />
</span>
          <Select
            id="dt-kind"
            value={kind}
            onChange={(v) => setKind(v as DeployTargetKind)}
            options={TARGET_KINDS.map((k) => ({ value: k, label: t(`targets.kind.${k}`) }))}
          />
        </div>
        {kind === 'kubernetes' && (
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="dt-mode" className={LABEL}>
              {t('targets.connect.mode')}
            </label>
<HelpTip id="deploy.targetMode" />
</span>
            <Select
              id="dt-mode"
              value={mode}
              onChange={(v) => setMode(v as 'deployment' | 'kserve')}
              options={[
                { value: 'deployment', label: t('targets.connect.modeDeployment') },
                { value: 'kserve', label: t('targets.connect.modeKserve') },
              ]}
            />
          </div>
        )}
        {canAmbient && (
          <div className="flex items-start gap-1">
<label className="flex items-start gap-2 text-[13px] text-ink-800 dark:text-ink-100">
            <input type="checkbox" checked={ambient} onChange={(e) => setAmbient(e.target.checked)} />
            <span>
              {t('targets.connect.ambient')}
              <span className={`block ${HINT}`}>{t('targets.connect.ambientHint')}</span>
            </span>
          </label>
<HelpTip id="deploy.targetAmbient" />
</div>
        )}
        {CONN_FIELDS[kind]
          .filter((f) => !(useAmbient && f.part === 'credentials'))
          .map((f) => {
            const id = `dt-${f.key}`;
            const common = {
              id,
              className: INPUT,
              value: values[f.key] ?? '',
              onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [f.key]: e.target.value })),
            };
            return (
              <div key={f.key} className="space-y-1">
                <span className="inline-flex items-center gap-1">
                  <label htmlFor={id} className={LABEL}>
                    {(t as unknown as (k: string, o?: Record<string, unknown>) => string)(`targets.connect.field.${f.key}`)}
                    {f.required && !(useAmbient && f.key === 'api_server') ? ' *' : ''}
                  </label>
                  <HelpTip id={f.part === 'credentials' ? 'deploy.targetCredential' : 'deploy.targetField'} />
                </span>
                {f.multiline ? (
                  <textarea {...common} rows={4} autoComplete="off" spellCheck={false} />
                ) : (
                  <input {...common} type={f.secret ? 'password' : 'text'} autoComplete="off" />
                )}
              </div>
            );
          })}
        <p className={HINT}>{t('targets.connect.secretsHint')}</p>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}
