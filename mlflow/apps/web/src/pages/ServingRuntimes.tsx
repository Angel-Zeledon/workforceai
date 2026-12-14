/**
 * Workspace settings > Compute > Serving runtimes: the separate serving
 * processes deployments can run on, how many replicas each keeps, how they
 * scale, and the manifests to run them on Kubernetes or Docker Compose.
 */
import { RuntimePoolControl } from '@/components/serving/RuntimePoolControl';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Download, Gauge, Link2, Pencil, Play, Plus, Server, Sparkles, Square, Stethoscope, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { deployTargetsApi, gpuPoolsApi, servingRuntimesApi } from '@/api/endpoints';
import type {
  AutoscaleMetric,
  ManifestFormat,
  ServingRuntime,
  ServingRuntimeBody,
  ServingRuntimeHealth,
  ServingRuntimeEngine,
  ServingRuntimeList,
  VllmEngineConfig,
} from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CopyField } from '@/components/deploy/CopyField';
import { StatusChip } from '@/components/deploy/StatusChip';
import { AutoscaleCard } from '@/components/fleet/AutoscaleCard';
import { PodLogsPanel } from '@/components/fleet/PodLogsPanel';
import { HINT, INPUT, LABEL, NUM_INPUT, numOrNull, runtimeTone } from '@/components/serving/servingUi';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { settingsPath } from '@/nav/settingsSections';
import { useConfirmAction } from '@/components/useConfirmAction';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

export function ServingRuntimes() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const { isAdmin } = useWorkspaceAccess(wsId);
  const key = ['serving-runtimes', wsId] as const;
  const list = useQuery({
    queryKey: key,
    queryFn: () => servingRuntimesApi.list(wsId),
    enabled: !!wsId,
    refetchInterval: (q) => (q.state.status === 'error' ? false : 15_000),
  });
  const [editing, setEditing] = useState<ServingRuntime | 'new' | null>(null);
  const [removing, setRemoving] = useState<ServingRuntime | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const remove = useMutation({
    mutationFn: (id: string) => servingRuntimesApi.remove(id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });

  const data = list.data;
  const cap = data?.limits.max_serving_runtimes ?? null;
  const full = data != null && cap != null && data.limits.runtimes >= cap;

  return (
    <div className="space-y-5" data-testid="serving-runtimes">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            <WithHelp id="deploy.servingRuntime">{t('serving.runtimes.title')}</WithHelp>
          </h2>
          <p className="hint mt-1 max-w-2xl">{t('serving.runtimes.subtitle')}</p>
        </div>
        {isAdmin && (
          <Button variant="primary" icon={Plus} disabled={!data || full} onClick={() => setEditing('new')}>
            {t('serving.runtimes.add')}
          </Button>
        )}
      </div>

      {data && cap != null && (
        <p className={HINT}>
          {t('serving.runtimes.limits', {
            used: data.limits.runtimes,
            max: cap,
            replicas: data.limits.max_runtime_replicas ?? '-',
          })}{' '}
          <Link to={settingsPath(wsId, 'usage')} className="text-accent-600 hover:underline dark:text-accent-400">
            {t('serving.limitsLink')}
          </Link>
        </p>
      )}

      <section aria-label={t('serving.runtimes.listLabel')}>
        {list.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {list.error && <ErrorBanner error={list.error} />}
        {data && data.items.length === 0 && (
          <div className="card text-sm text-ink-500">{t('serving.runtimes.empty')}</div>
        )}
        {data && data.items.length > 0 && (
          <ul className="space-y-3">
            {data.items.map((r) => (
              <RuntimeRow
                key={r.id}
                runtime={r}
                launcher={data.launcher}
                wsId={wsId}
                isAdmin={isAdmin}
                onEdit={() => setEditing(r)}
                onRemove={() => {
                  remove.reset();
                  setRemoving(r);
                }}
                onChanged={refresh}
              />
            ))}
          </ul>
        )}
      </section>

      {editing && data && (
        <RuntimeDialog
          wsId={wsId}
          runtime={editing === 'new' ? null : editing}
          limits={data.limits}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={t('serving.runtimes.removeTitle')}
        body={t('serving.runtimes.removeBody', { name: removing?.name ?? '' })}
        confirmLabel={t('serving.runtimes.remove')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing.id)}
        onClose={() => setRemoving(null)}
      />
    </div>
  );
}

function RuntimeRow({
  runtime: r,
  launcher,
  wsId,
  isAdmin,
  onEdit,
  onRemove,
  onChanged,
}: {
  runtime: ServingRuntime;
  launcher: ServingRuntimeList['launcher'];
  wsId: string;
  isAdmin: boolean;
  onEdit: () => void;
  onRemove: () => void;
  onChanged: () => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('deploy');
  const [health, setHealth] = useState<ServingRuntimeHealth | null>(null);
  const [panel, setPanel] = useState<'apply' | 'llm' | null>(null);
  const [fleetOpen, setFleetOpen] = useState(false);
  const check = useMutation({ mutationFn: () => servingRuntimesApi.health(r.id), onSuccess: setHealth });
  const power = useMutation({
    mutationFn: (action: 'start' | 'stop') =>
      action === 'start' ? servingRuntimesApi.start(r.id) : servingRuntimesApi.stop(r.id),
    onSuccess: onChanged,
  });
  const download = useMutation({
    mutationFn: (format: ManifestFormat) => servingRuntimesApi.downloadManifests(r.id, r.name, format),
  });
  const err = check.error ?? power.error ?? download.error;
  const running = r.status === 'ready' || r.status === 'starting';

  return (
    <>
      {dialog}
    <li className="card space-y-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
          <Server size={14} aria-hidden className="text-ink-500" />
          {r.name}
        </span>
        <StatusChip tone={runtimeTone[r.status]}>{t(`serving.runtimeStatus.${r.status}`)}</StatusChip>
      </div>
      <p className="text-xs text-ink-600 dark:text-ink-300">
        {t('serving.runtime.replicas', { min: r.min_replicas, max: r.max_replicas })}
        {' · '}
        {t('serving.runtimes.resources', { cpu: r.cpu, memory: r.memory_mb, models: r.max_models })}
        {r.gpu ? ` · ${t('serving.runtime.gpuOn', { n: r.gpu_count })}` : ''}
        {' · '}
        {t('serving.runtimes.scaleOn', {
          metric: t(`serving.runtimes.metric.${r.autoscale_metric}`),
          target: r.autoscale_target ?? '-',
        })}
        {r.scale_to_zero ? ` · ${t('serving.runtimes.scalesToZero')}` : ''}
        {r.engine === 'vllm' ? ` · ${t('targets.runtime.engineVllm')}` : ''}
      </p>
      {r.status_detail && <p className="text-xs text-ink-500">{r.status_detail}</p>}
      <p className="text-xs text-ink-500">
        {r.deployments.length === 0
          ? t('serving.runtimes.noDeployments')
          : t('serving.runtimes.deployments', { list: r.deployments.map((d) => d.endpoint_slug).join(', ') })}
        {r.checked_at ? ` · ${t('serving.runtimes.checkedAt', { date: formatDateTime(r.checked_at) })}` : ''}
      </p>
      {health && (
        <p role="status" className="text-xs text-ink-700 dark:text-ink-200">
          {t(health.ready ? 'serving.runtime.healthReady' : 'serving.runtime.healthNotReady', {
            status: t(`serving.runtimeStatus.${health.status}`),
            models: health.models_loaded ?? '-',
          })}
          {health.detail ? ` ${health.detail}` : ''}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button icon={Stethoscope} disabled={check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? t('serving.runtime.checking') : t('serving.runtime.check')}
        </Button>
        {isAdmin && launcher === 'process' && (
          <Button
            icon={running ? Square : Play}
            disabled={power.isPending}
            onClick={() => (running ? ask({ kind: 'stop', name: r.name, onConfirm: () => power.mutate('stop') }) : power.mutate('start'))}
          >
            {running ? t('serving.runtimes.stop') : t('serving.runtimes.start')}
          </Button>
        )}
        <Button icon={Download} disabled={download.isPending} onClick={() => download.mutate('kubernetes')}>
          {t('serving.runtimes.manifestK8s')}
        </Button>
        <Button icon={Download} disabled={download.isPending} onClick={() => download.mutate('compose')}>
          {t('serving.runtimes.manifestCompose')}
        </Button>
        <Button icon={Gauge} aria-expanded={fleetOpen} onClick={() => setFleetOpen(!fleetOpen)}>
          {t('fleet.runtimeOps.toggle')}
        </Button>
        {isAdmin && (
          <Button icon={Link2} onClick={() => setPanel('apply')}>
            {t('targets.runtime.applyToTarget')}
          </Button>
        )}
        {r.engine === 'vllm' && (
          <Button icon={Sparkles} onClick={() => setPanel('llm')}>
            {t('targets.runtime.llmSettings')}
          </Button>
        )}
        {isAdmin && (
          <>
            <Button variant="ghost" icon={Pencil} onClick={onEdit}>
              {t('serving.runtimes.edit')}
            </Button>
            <Button variant="ghost" icon={Trash2} onClick={onRemove}>
              {t('serving.runtimes.remove')}
            </Button>
          </>
        )}
      </div>
      {isAdmin && <RuntimePoolControl runtime={r} wsId={wsId} onChanged={onChanged} />}
      {launcher === 'external' && <p className="text-xs text-ink-500">{t('serving.runtimes.externalHint')}</p>}
      {fleetOpen && (
        <div className="space-y-4 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
          <AutoscaleCard wsId={wsId} runtimeId={r.id} isAdmin={isAdmin} />
          {isAdmin && r.compute_pool_id && <PodLogsPanel wsId={wsId} scope="runtime" id={r.id} />}
        </div>
      )}
      {err && <PlanLimitNotice error={err} workspaceId={wsId} />}
      {panel === 'apply' && <ApplyDialog runtime={r} wsId={wsId} onClose={() => setPanel(null)} />}
      {panel === 'llm' && <LlmDialog runtime={r} onClose={() => setPanel(null)} />}
    </li>
    </>
  );
}

function RuntimeDialog({
  wsId,
  runtime,
  limits,
  onClose,
  onDone,
}: {
  wsId: string;
  runtime: ServingRuntime | null;
  limits: ServingRuntimeList['limits'];
  onClose: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation('deploy');
  const [name, setName] = useState(runtime?.name ?? '');
  const [minR, setMinR] = useState(String(runtime?.min_replicas ?? 1));
  const [maxR, setMaxR] = useState(String(runtime?.max_replicas ?? 1));
  const [toZero, setToZero] = useState(runtime?.scale_to_zero ?? false);
  const [metric, setMetric] = useState<AutoscaleMetric>(runtime?.autoscale_metric ?? 'cpu');
  const [target, setTarget] = useState(runtime?.autoscale_target == null ? '' : String(runtime.autoscale_target));
  const [gpu, setGpu] = useState(runtime?.gpu ?? false);
  const [gpuCount, setGpuCount] = useState(String(runtime?.gpu_count ?? 1));
  const [cpu, setCpu] = useState(String(runtime?.cpu ?? 1));
  const [memory, setMemory] = useState(String(runtime?.memory_mb ?? 1024));
  const [maxModels, setMaxModels] = useState(String(runtime?.max_models ?? 4));
  const [engine, setEngine] = useState<ServingRuntimeEngine>(runtime?.engine ?? 'standard');
  const ec: VllmEngineConfig = runtime?.engine_config ?? {};
  const [vModel, setVModel] = useState(ec.model ?? '');
  const [vLen, setVLen] = useState(ec.max_model_len == null ? '' : String(ec.max_model_len));
  const [vDtype, setVDtype] = useState<string>(ec.dtype ?? 'auto');
  const [vQuant, setVQuant] = useState<string>(ec.quantization ?? '');
  const [pool, setPool] = useState(runtime?.gpu_pool_id ?? '');
  const pools = useQuery({ queryKey: ['gpu-pools', wsId], queryFn: () => gpuPoolsApi.list(wsId) });

  const n = {
    minR: numOrNull(minR),
    maxR: numOrNull(maxR),
    target: numOrNull(target),
    gpuCount: numOrNull(gpuCount),
    cpu: numOrNull(cpu),
    memory: numOrNull(memory),
    maxModels: numOrNull(maxModels),
    vLen: numOrNull(vLen),
  };
  const replicaCap = limits.max_runtime_replicas;
  const valid =
    name.trim() !== '' &&
    n.minR != null &&
    n.minR >= 0 &&
    n.maxR != null &&
    n.maxR >= 1 &&
    n.maxR >= n.minR &&
    (replicaCap == null || n.maxR <= replicaCap) &&
    (!gpu || (n.gpuCount != null && n.gpuCount >= 1)) &&
    n.cpu != null &&
    n.cpu > 0 &&
    n.memory != null &&
    n.memory >= 128 &&
    n.maxModels != null &&
    n.maxModels >= 1 &&
    (engine !== 'vllm' || (vModel.trim() !== '' && (n.vLen == null || n.vLen >= 1)));

  const save = useMutation({
    mutationFn: () => {
      const body: ServingRuntimeBody & { name: string } = {
        name: name.trim(),
        min_replicas: Math.round(n.minR as number),
        max_replicas: Math.round(n.maxR as number),
        scale_to_zero: toZero,
        autoscale_metric: metric,
        autoscale_target: n.target,
        gpu,
        gpu_count: gpu ? Math.round(n.gpuCount as number) : 0,
        cpu: n.cpu as number,
        memory_mb: Math.round(n.memory as number),
        max_models: Math.round(n.maxModels as number),
        engine,
        gpu_pool_id: pool || null,
        engine_config:
          engine === 'vllm'
            ? {
                model: vModel.trim(),
                ...(n.vLen != null ? { max_model_len: Math.round(n.vLen) } : {}),
                dtype: vDtype as VllmEngineConfig['dtype'],
                quantization: (vQuant || null) as VllmEngineConfig['quantization'],
              }
            : null,
      };
      return runtime ? servingRuntimesApi.update(runtime.id, body) : servingRuntimesApi.create(wsId, body);
    },
    onSuccess: onDone,
  });

  const num = (id: string, label: string, value: string, set: (v: string) => void, min: number, max?: number | null) => (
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
        onChange={(e) => set(e.target.value)}
      />
    </div>
  );

  return (
    <Dialog
      open
      onClose={onClose}
      title={runtime ? t('serving.runtimes.editTitle') : t('serving.runtimes.addTitle')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!valid || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t('serving.saving') : t('serving.save')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="space-y-1">
          <div className="flex items-center gap-1">
            <label htmlFor="rt-name" className={LABEL}>
            {t('serving.runtimes.name')}
          </label>
            <HelpTip id="workspace.srvRuntimeName" />
          </div>
          <input id="rt-name" className={INPUT} value={name} maxLength={128} onChange={(e) => setName(e.target.value)} />
        </div>
        <p className={LABEL}>
          <WithHelp id="deploy.replica">{t('serving.runtimes.replicasTitle')}</WithHelp>
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {num('rt-min', t('serving.runtimes.minReplicas'), minR, setMinR, 0, replicaCap)}
          {num('rt-max', t('serving.runtimes.maxReplicas'), maxR, setMaxR, 1, replicaCap)}
        </div>
        {replicaCap != null && <p className={HINT}>{t('serving.runtimes.replicaCap', { max: replicaCap })}</p>}
        <div className="flex items-start gap-2.5">
          <Switch checked={toZero} onChange={setToZero} aria-label={t('serving.runtimes.scaleToZero')} />
          <div>
            <span className="text-[13px] text-ink-800 dark:text-ink-100">
              <WithHelp id="deploy.scaleToZero">{t('serving.runtimes.scaleToZero')}</WithHelp>
            </span>
            <p className={HINT}>
              <WithHelp id="deploy.coldStart">{t('serving.runtimes.coldStartNote')}</WithHelp>
            </p>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="rt-metric" className={LABEL}>
                {t('serving.runtimes.autoscaleMetric')}
              </label>
              <HelpTip id="deploy.autoscaling" />
            </div>
            <Select
              id="rt-metric"
              value={metric}
              onChange={(v) => setMetric(v as AutoscaleMetric)}
              options={(['cpu', 'rps', 'latency'] as const).map((m) => ({
                value: m,
                label: t(`serving.runtimes.metric.${m}`),
              }))}
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center gap-1">
              <label htmlFor="rt-target" className={LABEL}>
              {t(`serving.runtimes.target.${metric}`)}
            </label>
              <HelpTip id="deploy.slo" />
            </div>
            <input
              id="rt-target"
              type="number"
              min={0}
              className={NUM_INPUT}
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            />
          </div>
        </div>
        <div className="flex items-start gap-2.5">
          <Switch
            checked={gpu}
            disabled={!limits.gpu_allowed}
            onChange={setGpu}
            aria-label={t('serving.runtimes.gpu')}
          />
          <div>
            <span className="text-[13px] text-ink-800 dark:text-ink-100">{t('serving.runtimes.gpu')}</span>
            {!limits.gpu_allowed && <p className={HINT}>{t('serving.runtimes.gpuNotAllowed')}</p>}
          </div>
        </div>
        {gpu && num('rt-gpus', t('serving.runtimes.gpuCount'), gpuCount, setGpuCount, 1)}
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="rt-engine" className={LABEL}>
            {t('targets.runtime.engine')}
          </label>
<HelpTip id="deploy.targetEngine" />
</span>
          <Select
            id="rt-engine"
            value={engine}
            onChange={(v) => setEngine(v as ServingRuntimeEngine)}
            options={[
              { value: 'standard', label: t('targets.runtime.engineStandard') },
              { value: 'vllm', label: t('targets.runtime.engineVllm') },
            ]}
          />
        </div>
        {engine === 'vllm' && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1 sm:col-span-2">
              <span className="inline-flex items-center gap-1">
<label htmlFor="rt-vmodel" className={LABEL}>
                {t('targets.deploy.vllmModel')}
              </label>
<HelpTip id="deploy.vllm" />
</span>
              <input id="rt-vmodel" className={INPUT} value={vModel} onChange={(e) => setVModel(e.target.value)} />
            </div>
            {num('rt-vlen', t('targets.deploy.vllmMaxLen'), vLen, setVLen, 1)}
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="rt-vdtype" className={LABEL}>
                {t('targets.deploy.vllmDtype')}
              </label>
<HelpTip id="deploy.vllm" />
</span>
              <Select
                id="rt-vdtype"
                value={vDtype}
                onChange={setVDtype}
                options={['auto', 'half', 'float16', 'bfloat16', 'float32'].map((x) => ({ value: x, label: x }))}
              />
            </div>
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="rt-vquant" className={LABEL}>
                {t('targets.deploy.vllmQuant')}
              </label>
<HelpTip id="deploy.vllmQuant" />
</span>
              <Select
                id="rt-vquant"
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
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="rt-pool" className={LABEL}>
{t('targets.deploy.gpuPool')}
</label>
<HelpTip id="deploy.gpuPool" />
</span>
          <Select
            id="rt-pool"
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
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {num('rt-cpu', t('serving.runtimes.cpu'), cpu, setCpu, 0)}
          {num('rt-mem', t('serving.runtimes.memory'), memory, setMemory, 128)}
          {num('rt-models', t('serving.runtimes.maxModels'), maxModels, setMaxModels, 1)}
        </div>
        {save.error && <PlanLimitNotice error={save.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

function ApplyDialog({ runtime, wsId, onClose }: { runtime: ServingRuntime; wsId: string; onClose: () => void }) {
  const { t } = useTranslation('deploy');
  const targets = useQuery({ queryKey: ['deploy-targets', wsId], queryFn: () => deployTargetsApi.list(wsId) });
  const k8s = (targets.data?.items ?? []).filter((x) => x.kind === 'kubernetes');
  const [targetId, setTargetId] = useState('');
  const [image, setImage] = useState('');
  const chosen = targetId || k8s[0]?.id || '';
  const apply = useMutation({
    mutationFn: () => servingRuntimesApi.applyToTarget(runtime.id, { target_id: chosen, ...(image.trim() ? { image: image.trim() } : {}) }),
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('targets.runtime.applyTitle', { name: runtime.name })}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button variant="primary" disabled={!chosen || apply.isPending} onClick={() => apply.mutate()}>
            {apply.isPending ? t('targets.runtime.applying') : t('targets.runtime.applySubmit')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {k8s.length === 0 && !targets.isLoading ? (
          <p className={HINT}>{t('targets.runtime.noK8s')}</p>
        ) : (
          <div className="space-y-1">
            <span className="inline-flex items-center gap-1">
<label htmlFor="ap-target" className={LABEL}>
              {t('targets.runtime.target')}
            </label>
<HelpTip id="deploy.targetApply" />
</span>
            <Select
              id="ap-target"
              value={chosen}
              onChange={setTargetId}
              options={k8s.map((x) => ({ value: x.id, label: x.name }))}
            />
          </div>
        )}
        <div className="space-y-1">
          <span className="inline-flex items-center gap-1">
<label htmlFor="ap-image" className={LABEL}>
            {t('targets.runtime.image')}
          </label>
<HelpTip id="deploy.targetImage" />
</span>
          <input id="ap-image" className={INPUT} value={image} onChange={(e) => setImage(e.target.value)} />
        </div>
        {apply.data && (
          <p role="status" className="text-xs text-ink-700 dark:text-ink-200">
            {t('targets.runtime.applied', { namespace: apply.data.namespace, list: apply.data.applied.join(', ') })}
          </p>
        )}
        {apply.error && <PlanLimitNotice error={apply.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}

function LlmDialog({ runtime, onClose }: { runtime: ServingRuntime; onClose: () => void }) {
  const { t } = useTranslation('deploy');
  const q = useQuery({ queryKey: ['serving-runtime-llm', runtime.id], queryFn: () => servingRuntimesApi.llm(runtime.id) });
  const d = q.data;
  return (
    <Dialog open onClose={onClose} title={t('targets.runtime.llmTitle', { name: runtime.name })} footer={<Button onClick={onClose}>{t('actions.close', { ns: 'common' })}</Button>}>
      <div className="space-y-3">
        <p className={HINT}>{t('targets.runtime.llmIntro')}</p>
        {q.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
        {q.error && <p className="error">{errorMessage(q.error)}</p>}
        {d && (
          <>
            <CopyField label={t('targets.runtime.llmBaseUrl')} value={d.provider.base_url} />
            <CopyField label={t('targets.runtime.llmServedName')} value={d.served_model_name} />
            <CopyField label={t('targets.runtime.llmModel')} value={d.model} />
            <CopyField label={t('targets.runtime.llmRuntimeUrl')} value={d.runtime_url} />
            <p className={HINT}>{t('targets.runtime.llmProtocol', { protocol: d.provider.protocol, kind: d.provider.kind })}</p>
          </>
        )}
      </div>
    </Dialog>
  );
}
