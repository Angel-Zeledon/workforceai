/**
 * Models running on one deploy target: state, endpoint, revisions with their
 * traffic split, and the actions on them (deploy, new revision / canary,
 * traffic, rollback, sync, scaling, remove).
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Gauge, GitBranch, RefreshCw, Rocket, Shuffle, Trash2, Undo2 } from 'lucide-react';
import { deployTargetsApi, gpuPoolsApi } from '@/api/endpoints';
import type {
  TargetAutoscaleMetric,
  DeployTarget,
  DeployTargetList,
  TargetAutoscale,
  TargetDeployBody,
  TargetDeployment,
  TargetDeploymentCreated,
  TargetDeploymentEngine,
  TargetResources,
  TargetRevision,
} from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CopyField } from '@/components/deploy/CopyField';
import { StatusChip } from '@/components/deploy/StatusChip';
import { HINT, INPUT, LABEL, NUM_INPUT, numOrNull } from '@/components/serving/servingUi';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { compactResources, replicasWithin, stateIsBusy, stateTone } from './targetUi';

type Limits = DeployTargetList['limits'];

export function TargetModels({
  target,
  limits,
  wsId,
  isAdmin,
}: {
  target: DeployTarget;
  limits: Limits;
  wsId: string;
  isAdmin: boolean;
}) {
  const { t } = useTranslation('deploy');
  const key = ['target-deployments', target.id] as const;
  const list = useQuery({
    queryKey: key,
    queryFn: () => deployTargetsApi.deployments(target.id),
    // The apply runs in the background: follow it while something is still moving.
    refetchInterval: (q) => {
      if (q.state.status === 'error') return false;
      return q.state.data?.items.some((d) => stateIsBusy(d.state)) ? 4_000 : 30_000;
    },
  });
  const items = list.data?.items ?? [];
  return (
    <div className="space-y-2 border-t border-ink-100 pt-2.5 dark:border-ink-800">
      <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('targets.models.title')}</h3>
      {list.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {!list.isLoading && items.length === 0 && <p className="text-xs text-ink-500">{t('targets.models.none')}</p>}
      <ul className="space-y-2">
        {items.map((d) => (
          <ModelRow
            key={d.id}
            deployment={d}
            target={target}
            limits={limits}
            wsId={wsId}
            isAdmin={isAdmin}
            onChanged={() => void list.refetch()}
          />
        ))}
      </ul>
    </div>
  );
}

function ModelRow({
  deployment: d,
  target,
  limits,
  wsId,
  isAdmin,
  onChanged,
}: {
  deployment: TargetDeployment;
  target: DeployTarget;
  limits: Limits;
  wsId: string;
  isAdmin: boolean;
  onChanged: () => void;
}) {
  const { t } = useTranslation('deploy');
  const { canWrite } = useWorkspaceAccess(wsId);
  const [dialog, setDialog] = useState<'revision' | 'traffic' | 'scaling' | 'remove' | 'rollback' | null>(null);
  const close = () => setDialog(null);
  const done = () => {
    setDialog(null);
    onChanged();
  };
  const sync = useMutation({ mutationFn: () => deployTargetsApi.sync(d.id), onSuccess: onChanged });
  const revisions = d.revisions ?? [];
  const live = revisions.filter((r) => r.state === 'live');

  return (
    <li className="space-y-2 rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="font-medium text-ink-900 dark:text-ink-50">{d.name}</span>
        <StatusChip tone="neutral" icon={null}>
          {t(`targets.engine.${d.engine}`)}
        </StatusChip>
        <StatusChip tone={stateTone[d.state]}>{t(`targets.state.${d.state}`)}</StatusChip>
        {d.last_sync_at && (
          <span className="text-xs text-ink-500">{t('targets.models.synced', { date: formatDateTime(d.last_sync_at) })}</span>
        )}
      </div>
      {d.state_detail && <p className="text-xs text-ink-500">{d.state_detail}</p>}
      {d.endpoint_url && (
        <p className="text-xs text-ink-600 dark:text-ink-300">
          {t('targets.models.endpoint')} <code className="break-all">{d.endpoint_url}</code>
        </p>
      )}
      {revisions.length > 0 && (
        <table className="w-full text-left text-xs">
          <caption className="sr-only">{t('targets.models.revisions')}</caption>
          <thead className="text-ink-500">
            <tr>
              <th className="py-1 pr-3 font-medium">{t('targets.models.rev')}</th>
              <th className="py-1 pr-3 font-medium">{t('targets.models.slot')}</th>
              <th className="py-1 pr-3 font-medium">{t('targets.models.revState')}</th>
              <th className="py-1 pr-3 font-medium">{t('targets.models.traffic')}</th>
              <th className="py-1 font-medium">{t('targets.models.note')}</th>
            </tr>
          </thead>
          <tbody>
            {revisions.map((r) => (
              <tr key={r.id} className="text-ink-800 dark:text-ink-100">
                <td className="py-1 pr-3">
                  {t('targets.models.revNumber', { n: r.seq })}
                  {r.id === d.current_revision_id ? ` · ${t('targets.models.current')}` : ''}
                </td>
                <td className="py-1 pr-3">{r.label ?? r.slot}</td>
                <td className="py-1 pr-3">{t(`targets.revisionState.${r.state}`)}</td>
                <td className="py-1 pr-3">{r.percent}%</td>
                <td className="py-1">{r.note ?? ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="flex flex-wrap gap-2">
        {canWrite && (
          <Button icon={RefreshCw} disabled={sync.isPending} onClick={() => sync.mutate()}>
            {t('targets.models.sync')}
          </Button>
        )}
        {isAdmin && (
          <>
            <Button icon={GitBranch} onClick={() => setDialog('revision')}>
              {t('targets.models.newRevision')}
            </Button>
            <Button icon={Shuffle} disabled={live.length < 2} onClick={() => setDialog('traffic')}>
              {t('targets.models.trafficAction')}
            </Button>
          </>
        )}
        {canWrite && (
          <Button icon={Undo2} disabled={revisions.length < 2} onClick={() => setDialog('rollback')}>
            {t('targets.models.rollback')}
          </Button>
        )}
        {isAdmin && (
          <>
            <Button icon={Gauge} onClick={() => setDialog('scaling')}>
              {t('targets.models.scaling')}
            </Button>
            <Button variant="ghost" icon={Trash2} onClick={() => setDialog('remove')}>
              {t('targets.models.remove')}
            </Button>
          </>
        )}
      </div>
      {sync.error && <PlanLimitNotice error={sync.error} workspaceId={wsId} />}
      {dialog === 'revision' && (
        <RevisionDialog deployment={d} target={target} wsId={wsId} onClose={close} onDone={done} />
      )}
      {dialog === 'traffic' && <TrafficDialog deployment={d} live={live} wsId={wsId} onClose={close} onDone={done} />}
      {dialog === 'scaling' && (
        <ScalingDialog deployment={d} target={target} limits={limits} wsId={wsId} onClose={close} onDone={done} />
      )}
      {dialog === 'remove' && <RemoveDialog deployment={d} wsId={wsId} onClose={close} onDone={done} />}
      {dialog === 'rollback' && <RollbackDialog deployment={d} wsId={wsId} onClose={close} onDone={done} />}
    </li>
  );
}

function RollbackDialog({
  deployment: d,
  wsId,
  onClose,
  onDone,
}: {
  deployment: TargetDeployment;
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const run = useMutation({ mutationFn: () => deployTargetsApi.rollback(d.id), onSuccess: onDone });
  return (
    <Dialog
      open
      size="sm"
      onClose={onClose}
      title={t('targets.rollback.title')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" icon={Undo2} disabled={run.isPending} onClick={() => run.mutate()}>
            {t('targets.models.rollback')}
          </Button>
        </>
      }
    >
      <p className="text-[13px] text-ink-700 dark:text-ink-200">{t('targets.rollback.body', { name: d.name })}</p>
      {run.error && <PlanLimitNotice error={run.error} workspaceId={wsId} />}
    </Dialog>
  );
}

function RemoveDialog({
  deployment: d,
  wsId,
  onClose,
  onDone,
}: {
  deployment: TargetDeployment;
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [forget, setForget] = useState(false);
  const run = useMutation({ mutationFn: () => deployTargetsApi.removeDeployment(d.id, forget), onSuccess: onDone });
  return (
    <ConfirmDialog
      open
      title={t('targets.removeModel.title')}
      body={
        <div className="space-y-2">
          <p>{t('targets.removeModel.body', { name: d.name })}</p>
          <div className="flex items-start gap-1">
<label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" checked={forget} onChange={(e) => setForget(e.target.checked)} />
            <span>
              {t('targets.removeModel.forget')}
              <span className={`block ${HINT}`}>{t('targets.removeModel.forgetHint')}</span>
            </span>
          </label>
<HelpTip id="deploy.targetForget" />
</div>
          {run.error && <PlanLimitNotice error={run.error} workspaceId={wsId} />}
        </div>
      }
      confirmLabel={t('targets.models.remove')}
      pending={run.isPending}
      onConfirm={() => run.mutate()}
      onClose={onClose}
    />
  );
}

function TrafficDialog({
  deployment: d,
  live,
  wsId,
  onClose,
  onDone,
}: {
  deployment: TargetDeployment;
  live: TargetRevision[];
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [first, second] = live;
  const [pct, setPct] = useState(first?.percent ?? 100);
  const save = useMutation({
    mutationFn: () => {
      if (!first || !second) throw new Error('two live revisions are needed');
      return deployTargetsApi.setTraffic(d.id, { [first.id]: pct, [second.id]: 100 - pct });
    },
    onSuccess: onDone,
  });
  if (!first || !second) return null;
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.traffic.title')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
            {t('targets.traffic.apply')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <span className="inline-flex items-center gap-1">
<label htmlFor="tt-split" className={LABEL}>
{t('targets.traffic.split')}
</label>
<HelpTip id="deploy.targetTraffic" />
</span>
        <input
          id="tt-split"
          type="range"
          min={0}
          max={100}
          step={5}
          value={pct}
          className="w-full"
          aria-label={t('targets.traffic.sliderAria', { n: first.seq })}
          onChange={(e) => setPct(Number(e.target.value))}
        />
        <p className="text-[13px] text-ink-800 dark:text-ink-100">
          {t('targets.traffic.row', { n: first.seq, percent: pct })}
          {' · '}
          {t('targets.traffic.row', { n: second.seq, percent: 100 - pct })}
        </p>
        <p className={HINT}>{t('targets.traffic.hint')}</p>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

/** Source of the model of a deployment or revision: a registered version or a trial, as plain ids. */
function SourceFields({
  version,
  trial,
  setVersion,
  setTrial,
}: {
  version: string;
  trial: string;
  setVersion: (v: string) => void;
  setTrial: (v: string) => void;
}) {
  const { t } = useTranslation('deploy');
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <div className="space-y-1">
        <span className="inline-flex items-center gap-1">
<label htmlFor="td-version" className={LABEL}>
          {t('targets.deploy.version')}
        </label>
<HelpTip id="deploy.targetModelSource" />
</span>
        <input id="td-version" className={INPUT} value={version} onChange={(e) => setVersion(e.target.value)} />
      </div>
      <div className="space-y-1">
        <span className="inline-flex items-center gap-1">
<label htmlFor="td-trial" className={LABEL}>
          {t('targets.deploy.trial')}
        </label>
<HelpTip id="deploy.targetModelSource" />
</span>
        <input id="td-trial" className={INPUT} value={trial} onChange={(e) => setTrial(e.target.value)} />
      </div>
      <p className={`sm:col-span-2 ${HINT}`}>{t('targets.deploy.sourceHint')}</p>
    </div>
  );
}

function RevisionDialog({
  deployment: d,
  target,
  wsId,
  onClose,
  onDone,
}: {
  deployment: TargetDeployment;
  target: DeployTarget;
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [version, setVersion] = useState('');
  const [trial, setTrial] = useState('');
  const [image, setImage] = useState('');
  const [percent, setPercent] = useState(target.partial_traffic ? '10' : '100');
  const [note, setNote] = useState('');
  const pct = numOrNull(percent);
  const hasSource =
    d.engine === 'image' ? image.trim() !== '' : d.engine === 'vllm' || version.trim() !== '' || trial.trim() !== '';
  const valid = hasSource && pct != null && pct >= 1 && pct <= 100 && (target.partial_traffic || pct === 100);
  const save = useMutation({
    mutationFn: () =>
      deployTargetsApi.addRevision(d.id, {
        ...(version.trim() ? { registered_model_version_id: version.trim() } : {}),
        ...(trial.trim() ? { trial_id: trial.trim() } : {}),
        ...(image.trim() ? { image: image.trim() } : {}),
        traffic_percent: Math.round(pct as number),
        ...(note.trim() ? { note: note.trim() } : {}),
      }),
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.revision.title', { name: d.name })}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!valid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t('targets.deploy.deploying') : t('targets.revision.submit')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {d.engine === 'image' ? (
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="tr-image" className={LABEL}>
              {t('targets.deploy.image')}
            </label>
<HelpTip id="deploy.targetImage" />
</span>
            <input id="tr-image" className={INPUT} value={image} onChange={(e) => setImage(e.target.value)} />
          </div>
        ) : (
          <SourceFields version={version} trial={trial} setVersion={setVersion} setTrial={setTrial} />
        )}
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="tr-percent" className={LABEL}>
{t('targets.revision.percent')}
</label>
<HelpTip id="deploy.targetTraffic" />
</span>
          <input
            id="tr-percent"
            type="number"
            min={1}
            max={100}
            className={NUM_INPUT}
            value={percent}
            disabled={!target.partial_traffic}
            onChange={(e) => setPercent(e.target.value)}
          />
          {!target.partial_traffic && <p className={HINT}>{t('targets.revision.noPartial')}</p>}
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="tr-note" className={LABEL}>
            {t('targets.revision.note')}
          </label>
<HelpTip id="deploy.revisionNote" />
</span>
          <input id="tr-note" className={INPUT} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
        </div>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

function AutoscaleFields({
  target,
  limits,
  minR,
  maxR,
  metric,
  tgt,
  zero,
  set,
}: {
  target: DeployTarget;
  limits: Limits;
  minR: string;
  maxR: string;
  metric: string;
  tgt: string;
  zero: boolean;
  set: {
    minR: (v: string) => void;
    maxR: (v: string) => void;
    metric: (v: string) => void;
    tgt: (v: string) => void;
    zero: (v: boolean) => void;
  };
}) {
  const { t } = useTranslation('deploy');
  const cap = limits.max_target_replicas;
  const num = (id: string, label: string, value: string, on: (v: string) => void, min: number, max?: number | null) => (
    <div className="space-y-1">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        type="number"
        min={min}
        max={max ?? undefined}
        className={NUM_INPUT}
        value={value}
        onChange={(e) => on(e.target.value)}
      />
    </div>
  );
  return (
    <>
      <p className={LABEL}>
        <WithHelp id="deploy.replica">{t('serving.runtimes.replicasTitle')}</WithHelp>
      </p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {num('ta-min', t('serving.runtimes.minReplicas'), minR, set.minR, zero ? 0 : 1, cap)}
        {num('ta-max', t('serving.runtimes.maxReplicas'), maxR, set.maxR, 1, cap)}
      </div>
      {cap != null && <p className={HINT}>{t('targets.deploy.replicaCap', { max: cap })}</p>}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="ta-metric" className={LABEL}>
{t('serving.runtimes.autoscaleMetric')}
</label>
<HelpTip id="deploy.autoscaling" />
</span>
          <Select
            id="ta-metric"
            value={metric}
            onChange={set.metric}
            options={target.autoscale_metrics.map((m) => ({ value: m, label: t(`targets.metric.${m}`) }))}
          />
        </div>
        {metric !== 'none' && num('ta-target', t('targets.deploy.metricTarget'), tgt, set.tgt, 0)}
      </div>
      {target.scale_to_zero && (
        <div className="flex items-start gap-1">
<label className="flex items-start gap-2 text-[13px] text-ink-800 dark:text-ink-100">
          <input type="checkbox" checked={zero} onChange={(e) => set.zero(e.target.checked)} />
          <span>
            {t('serving.runtimes.scaleToZero')}
          </span>
        </label>
<HelpTip id="deploy.scaleToZero" />
</div>
      )}
    </>
  );
}

function buildAutoscale(
  target: DeployTarget,
  v: { minR: string; maxR: string; metric: string; tgt: string; zero: boolean },
): TargetAutoscale | null {
  const minR = numOrNull(v.minR);
  const maxR = numOrNull(v.maxR);
  if (minR == null || maxR == null) return null;
  const zero = target.scale_to_zero && v.zero;
  const tgt = numOrNull(v.tgt);
  return {
    min_replicas: Math.round(minR),
    max_replicas: Math.round(maxR),
    metric: v.metric as TargetAutoscaleMetric,
    ...(v.metric !== 'none' && tgt != null ? { target: tgt } : {}),
    scale_to_zero: zero,
  };
}

function autoscaleValid(target: DeployTarget, limits: Limits, v: { minR: string; maxR: string; metric: string; zero: boolean }) {
  const minR = numOrNull(v.minR);
  const maxR = numOrNull(v.maxR);
  const zero = target.scale_to_zero && v.zero;
  return (
    minR != null &&
    maxR != null &&
    minR >= (zero ? 0 : 1) &&
    maxR >= 1 &&
    maxR >= minR &&
    replicasWithin(maxR, limits.max_target_replicas) &&
    target.autoscale_metrics.includes(v.metric as TargetAutoscaleMetric)
  );
}

function ScalingDialog({
  deployment: d,
  target,
  limits,
  wsId,
  onClose,
  onDone,
}: {
  deployment: TargetDeployment;
  target: DeployTarget;
  limits: Limits;
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const a = d.autoscale;
  const [minR, setMinR] = useState(String(a?.min_replicas ?? 1));
  const [maxR, setMaxR] = useState(String(a?.max_replicas ?? 1));
  const [metric, setMetric] = useState<string>(a?.metric ?? target.autoscale_metrics[0] ?? 'none');
  const [tgt, setTgt] = useState(a?.target == null ? '' : String(a.target));
  const [zero, setZero] = useState(a?.scale_to_zero ?? false);
  const v = { minR, maxR, metric, tgt, zero };
  const valid = autoscaleValid(target, limits, v);
  const save = useMutation({
    mutationFn: () => {
      const autoscale = buildAutoscale(target, v);
      return deployTargetsApi.scaling(d.id, autoscale ? { autoscale } : {});
    },
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.scaling.title', { name: d.name })}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!valid || save.isPending} onClick={() => save.mutate()}>
            {t('serving.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <AutoscaleFields
          target={target}
          limits={limits}
          {...v}
          set={{ minR: setMinR, maxR: setMaxR, metric: setMetric, tgt: setTgt, zero: setZero }}
        />
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

export function DeployDialog({
  target,
  limits,
  wsId,
  onClose,
  onDone,
}: {
  target: DeployTarget;
  limits: Limits;
  wsId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [engine, setEngine] = useState<TargetDeploymentEngine>('kit');
  const [version, setVersion] = useState('');
  const [trial, setTrial] = useState('');
  const [image, setImage] = useState('');
  const [cpu, setCpu] = useState('');
  const [memory, setMemory] = useState('');
  const [gpuCount, setGpuCount] = useState('0');
  const [gpuType, setGpuType] = useState('');
  const [instance, setInstance] = useState('');
  const [minR, setMinR] = useState('1');
  const [maxR, setMaxR] = useState('1');
  const [metric, setMetric] = useState<string>(target.autoscale_metrics.includes('cpu') ? 'cpu' : (target.autoscale_metrics[0] ?? 'none'));
  const [tgt, setTgt] = useState('');
  const [zero, setZero] = useState(false);
  const [pool, setPool] = useState('');
  const [vModel, setVModel] = useState('');
  const [vLen, setVLen] = useState('');
  const [vDtype, setVDtype] = useState('auto');
  const [vQuant, setVQuant] = useState('');
  const [monitor, setMonitor] = useState(false);
  const [created, setCreated] = useState<TargetDeploymentCreated | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const pools = useQuery({ queryKey: ['gpu-pools', wsId], queryFn: () => gpuPoolsApi.list(wsId) });
  const gpus = numOrNull(gpuCount) ?? 0;
  const usesGpu = engine === 'vllm' || gpus > 0;
  const v = { minR, maxR, metric, tgt, zero };
  const source =
    engine === 'image' ? image.trim() !== '' : engine === 'vllm' ? vModel.trim() !== '' : version.trim() !== '' || trial.trim() !== '';
  const valid = name.trim() !== '' && source && autoscaleValid(target, limits, v);

  const submit = async () => {
    setBusy(true);
    setError(null);
    const resources: TargetResources = compactResources({
      cpu: numOrNull(cpu),
      memory_mb: numOrNull(memory),
      gpu_count: gpus > 0 || engine === 'vllm' ? Math.max(gpus, engine === 'vllm' ? 1 : 0) : null,
      gpu_type: gpuType.trim(),
      instance_type: instance.trim(),
    });
    const body: TargetDeployBody = {
      name: name.trim(),
      engine,
      ...(engine === 'kit' && version.trim() ? { registered_model_version_id: version.trim() } : {}),
      ...(engine === 'kit' && trial.trim() ? { trial_id: trial.trim() } : {}),
      ...(engine === 'image' ? { image: image.trim() } : {}),
      ...(Object.keys(resources).length ? { resources } : {}),
      autoscale: buildAutoscale(target, v) ?? undefined,
      ...(usesGpu && pool ? { gpu_pool_id: pool } : {}),
      ...(engine === 'vllm'
        ? {
            vllm: {
              model: vModel.trim(),
              ...(numOrNull(vLen) != null ? { max_model_len: Math.round(numOrNull(vLen) as number) } : {}),
              dtype: vDtype as 'auto',
              ...(vQuant ? { quantization: vQuant as 'awq' } : {}),
            },
          }
        : {}),
      ...(monitor ? { monitor: true } : {}),
    };
    try {
      // Direct call (not a mutation): the monitor key never enters a cache.
      const res = await deployTargetsApi.deploy(target.id, body);
      void qc.invalidateQueries({ queryKey: ['target-deployments', target.id] });
      if (res.monitor?.key) setCreated(res);
      else onDone();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  if (created?.monitor) {
    return (
      <Dialog
        open
        onClose={onDone}
        title={t('targets.deploy.keyTitle')}
        footer={
          <Button variant="primary" onClick={onDone}>
            {t('monitorTab.saved')}
          </Button>
        }
      >
        <div className="space-y-3">
          <p className="text-[13px] text-ink-800 dark:text-ink-100">{t('targets.deploy.keyBody', { name: created.name })}</p>
          <CopyField label={t('monitorTab.ingestionKey')} value={created.monitor.key} />
        </div>
      </Dialog>
    );
  }

  const num = (id: string, label: string, value: string, on: (x: string) => void, min = 0) => (
    <div className="space-y-1">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input id={id} type="number" min={min} className={NUM_INPUT} value={value} onChange={(e) => on(e.target.value)} />
    </div>
  );

  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.deploy.title', { name: target.name })}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" icon={Rocket} disabled={!valid || busy} onClick={() => void submit()}>
            {busy ? t('targets.deploy.deploying') : t('targets.deploy.submit')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="td-name" className={LABEL}>
            {t('targets.deploy.name')}
          </label>
<HelpTip id="deploy.targetDeployName" />
</span>
          <input id="td-name" className={INPUT} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="td-engine" className={LABEL}>
            {t('targets.deploy.engine')}
          </label>
<HelpTip id="deploy.targetEngine" />
</span>
          <Select
            id="td-engine"
            value={engine}
            onChange={(x) => setEngine(x as TargetDeploymentEngine)}
            options={(['kit', 'vllm', 'image'] as const).map((e) => ({ value: e, label: t(`targets.engine.${e}`) }))}
          />
        </div>
        {engine === 'kit' && <SourceFields version={version} trial={trial} setVersion={setVersion} setTrial={setTrial} />}
        {engine === 'image' && (
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="td-image" className={LABEL}>
              {t('targets.deploy.image')}
            </label>
<HelpTip id="deploy.targetImage" />
</span>
            <input id="td-image" className={INPUT} value={image} onChange={(e) => setImage(e.target.value)} />
          </div>
        )}
        {engine === 'vllm' && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1 sm:col-span-2">
              <span className="inline-flex items-center gap-1">
<label htmlFor="td-vmodel" className={LABEL}>
                {t('targets.deploy.vllmModel')}
              </label>
<HelpTip id="deploy.vllm" />
</span>
              <input id="td-vmodel" className={INPUT} value={vModel} onChange={(e) => setVModel(e.target.value)} />
            </div>
            {num('td-vlen', t('targets.deploy.vllmMaxLen'), vLen, setVLen, 1)}
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="td-vdtype" className={LABEL}>
                {t('targets.deploy.vllmDtype')}
              </label>
<HelpTip id="deploy.vllm" />
</span>
              <Select
                id="td-vdtype"
                value={vDtype}
                onChange={setVDtype}
                options={['auto', 'half', 'float16', 'bfloat16', 'float32'].map((x) => ({ value: x, label: x }))}
              />
            </div>
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="td-vquant" className={LABEL}>
                {t('targets.deploy.vllmQuant')}
              </label>
<HelpTip id="deploy.vllmQuant" />
</span>
              <Select
                id="td-vquant"
                value={vQuant}
                onChange={setVQuant}
                options={[
                  { value: '', label: t('targets.deploy.noQuant') },
                  ...['awq', 'gptq', 'fp8', 'bitsandbytes'].map((x) => ({ value: x, label: x })),
                ]}
              />
            </div>
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {num('td-cpu', t('serving.runtimes.cpu'), cpu, setCpu)}
          {num('td-mem', t('serving.runtimes.memory'), memory, setMemory)}
          {num('td-gpus', t('serving.runtimes.gpuCount'), gpuCount, setGpuCount)}
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="td-gputype" className={LABEL}>
              {t('targets.deploy.gpuType')}
            </label>
<HelpTip id="deploy.targetResources" />
</span>
            <input id="td-gputype" className={INPUT} value={gpuType} onChange={(e) => setGpuType(e.target.value)} />
          </div>
          {target.kind !== 'kubernetes' && target.kind !== 'cloudrun' && (
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="td-instance" className={LABEL}>
                {t('targets.deploy.instanceType')}
              </label>
<HelpTip id="deploy.targetResources" />
</span>
              <input id="td-instance" className={INPUT} value={instance} onChange={(e) => setInstance(e.target.value)} />
            </div>
          )}
        </div>
        <AutoscaleFields
          target={target}
          limits={limits}
          {...v}
          set={{ minR: setMinR, maxR: setMaxR, metric: setMetric, tgt: setTgt, zero: setZero }}
        />
        {usesGpu && (
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="td-pool" className={LABEL}>
{t('targets.deploy.gpuPool')}
</label>
<HelpTip id="deploy.gpuPool" />
</span>
            <Select
              id="td-pool"
              value={pool}
              onChange={setPool}
              options={[
                { value: '', label: t('targets.deploy.noPool') },
                ...(pools.data?.items ?? []).map((p) => ({
                  value: p.id,
                  label: t('targets.gpuPools.option', { name: p.name, free: p.gpus_free }),
                })),
              ]}
            />
          </div>
        )}
        <div className="flex items-start gap-1">
<label className="flex items-start gap-2 text-[13px] text-ink-800 dark:text-ink-100">
          <input type="checkbox" checked={monitor} onChange={(e) => setMonitor(e.target.checked)} />
          <span>
            {t('targets.deploy.monitor')}
            <span className={`block ${HINT}`}>{t('targets.deploy.monitorHint')}</span>
          </span>
        </label>
<HelpTip id="deploy.externalDeployment" />
</div>
        {error != null && <PlanLimitNotice error={error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}
