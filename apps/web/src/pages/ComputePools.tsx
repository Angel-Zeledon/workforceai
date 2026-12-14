/**
 * Workspace settings > Compute > Managed compute: Kubernetes clusters, compute pools that
 * scale to zero (spot nodes, GPUs), and per-project quotas with what each project uses now.
 *
 * Admins connect a cluster (a kubeconfig, or the server's own access when allowed), add
 * pools, and set each project's priority and limits. Every member sees the pools, their
 * nodes, the queue and the usage.
 */
import { Activity, Boxes, Cloud, Gauge, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { computePoolsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type {
  ComputeCluster,
  ComputeClusterCreate,
  ComputePool,
  ComputePoolWrite,
  ComputePriority,
  ComputeProjectUsage,
  ComputePurpose,
  ProjectComputeQuotaWrite,
} from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { WithHelp } from '@/components/ui/HelpTip';

const PURPOSES: ComputePurpose[] = ['training', 'automl', 'notebooks', 'serving'];
const PRIORITIES: ComputePriority[] = ['low', 'normal', 'high'];
const WAIT_KEYS = ['quota_cpu', 'quota_memory', 'quota_gpus', 'quota_jobs', 'pool_full', 'no_api_url', 'cluster_error'] as const;

const STATUS_DOT: Record<string, string> = {
  ok: 'bg-success-500',
  error: 'bg-danger-500',
  unknown: 'bg-ink-400',
};

function num(v: string): number | null {
  if (v.trim() === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function Meter({ label, used, max, unit }: { label: string; used: number; max: number | null; unit?: string }) {
  const ratio = max ? Math.min(1, used / max) : 0;
  const tone = ratio >= 1 ? 'bg-red-500' : ratio >= 0.8 ? 'bg-amber-500' : 'bg-accent-600';
  return (
    <div className="min-w-[7rem] text-xs">
      <div className="flex justify-between gap-2 text-ink-600 dark:text-ink-300">
        <span>{label}</span>
        <span className="tabular-nums">
          {used}
          {max != null ? ` / ${max}` : ''}
          {unit ? ` ${unit}` : ''}
        </span>
      </div>
      {max != null && (
        <div className="mt-1 h-1.5 rounded bg-ink-200 dark:bg-ink-700" role="presentation">
          <div className={`h-1.5 rounded ${tone}`} style={{ width: `${Math.round(ratio * 100)}%` }} />
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ clusters

function ClusterForm({ wsId, inClusterAllowed, onDone }: { wsId: string; inClusterAllowed: boolean; onDone: () => void }) {
  const { t } = useTranslation('settings');
  const [form, setForm] = useState<ComputeClusterCreate>({ name: '', kind: 'kubeconfig', namespace: 'mymlflow-compute' });
  const create = useMutation({ mutationFn: () => computePoolsApi.createCluster(wsId, form), onSuccess: onDone });
  return (
    <form
      className="card space-y-3"
      aria-label={t('pools.clusterAdd')}
      onSubmit={(e) => {
        e.preventDefault();
        if (form.name.trim() && !create.isPending) create.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label className="field" htmlFor="cl-name">{t('pools.clusterName')}</label>
          <input id="cl-name" className="input" maxLength={64} value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </div>
        <div>
          <label className="field" htmlFor="cl-kind">{t('pools.clusterKind')}</label>
          <select id="cl-kind" className="input" value={form.kind}
            onChange={(e) => setForm({ ...form, kind: e.target.value as ComputeClusterCreate['kind'] })}>
            <option value="kubeconfig">{t('pools.kind.kubeconfig')}</option>
            {inClusterAllowed && <option value="in_cluster">{t('pools.kind.in_cluster')}</option>}
          </select>
        </div>
        <div>
          <label className="field" htmlFor="cl-ns">{t('pools.namespace')}</label>
          <input id="cl-ns" className="input" maxLength={63} value={form.namespace ?? ''}
            onChange={(e) => setForm({ ...form, namespace: e.target.value })} />
        </div>
      </div>
      {form.kind === 'kubeconfig' && (
        <div>
          <label className="field" htmlFor="cl-kc">
            <WithHelp id="workspace.computeKubeconfig">{t('pools.kubeconfig')}</WithHelp>
          </label>
          <textarea id="cl-kc" className="input font-mono text-xs" rows={6} value={form.kubeconfig ?? ''}
            onChange={(e) => setForm({ ...form, kubeconfig: e.target.value })} data-i18n-ignore />
          <p className="hint mt-1">{t('pools.kubeconfigHint')}</p>
        </div>
      )}
      {create.error && <PlanLimitNotice error={create.error} workspaceId={wsId} fallback={errorMessage(create.error)} />}
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-ghost" onClick={onDone}>{t('actions.cancel', { ns: 'common' })}</button>
        <button type="submit" className="btn-primary" disabled={create.isPending || !form.name.trim()}>
          {t('pools.clusterConnect')}
        </button>
      </div>
    </form>
  );
}

function ClusterRow({ wsId, c, onDelete }: { wsId: string; c: ComputeCluster; onDelete: () => void }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => computePoolsApi.checkCluster(wsId, c.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['compute-overview', wsId] }),
  });
  return (
    <li className="card flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Cloud size={14} aria-hidden className="text-ink-500" />
          <span className="font-medium text-ink-900 dark:text-ink-50">{c.name}</span>
          <span className="inline-flex items-center gap-1.5 text-xs">
            <span className={`h-2 w-2 rounded-full ${STATUS_DOT[c.status] ?? STATUS_DOT.unknown}`} aria-hidden />
            {t(`pools.clusterStatus.${c.status}`)}
          </span>
          <span className="pill-neutral">{t(`pools.kind.${c.kind}`)}</span>
        </div>
        <p className="text-xs text-ink-600 dark:text-ink-300">
          {t('pools.clusterLine', { namespace: c.namespace, pools: c.pools })}
          {c.server_version ? ` · ${c.server_version}` : ''}
        </p>
        {c.status_detail && <p className="text-xs text-danger-600">{c.status_detail}</p>}
        {check.error && <p className="error text-xs">{errorMessage(check.error)}</p>}
      </div>
      <div className="flex shrink-0 gap-2">
        <button type="button" className="btn-ghost text-xs" onClick={() => check.mutate()} disabled={check.isPending}>
          <RefreshCw size={13} aria-hidden /> {t('pools.check')}
        </button>
        <button type="button" className="btn-ghost text-xs" onClick={onDelete}>
          <Trash2 size={13} aria-hidden /> {t('pools.remove')}
        </button>
      </div>
    </li>
  );
}

// ------------------------------------------------------------------ pools

const EMPTY_POOL: ComputePoolWrite = {
  name: '',
  purposes: ['training', 'automl'],
  cpu: 2,
  memory_gb: 8,
  gpu_count: 0,
  spot: false,
  min_nodes: 0,
  max_nodes: 2,
  idle_seconds: 600,
};

function PoolForm({ wsId, clusters, onDone }: { wsId: string; clusters: ComputeCluster[]; onDone: () => void }) {
  const { t } = useTranslation('settings');
  const [form, setForm] = useState<ComputePoolWrite>({ ...EMPTY_POOL, cluster_id: clusters[0]?.id });
  const create = useMutation({ mutationFn: () => computePoolsApi.createPool(wsId, form), onSuccess: onDone });
  const set = (patch: ComputePoolWrite) => setForm({ ...form, ...patch });
  const numField = (id: string, key: 'cpu' | 'memory_gb' | 'gpu_count' | 'min_nodes' | 'max_nodes', label: string) => (
    <div>
      <label className="field" htmlFor={id}>{label}</label>
      <input id={id} className="input" type="number" min={0} step="any" value={form[key] ?? ''}
        onChange={(e) => set({ [key]: num(e.target.value) ?? 0 } as ComputePoolWrite)} />
    </div>
  );
  return (
    <form
      className="card space-y-3"
      aria-label={t('pools.poolAdd')}
      onSubmit={(e) => {
        e.preventDefault();
        if (form.name?.trim() && !create.isPending) create.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label className="field" htmlFor="pl-name">{t('pools.poolName')}</label>
          <input id="pl-name" className="input" maxLength={64} value={form.name ?? ''}
            onChange={(e) => set({ name: e.target.value })} />
        </div>
        <div>
          <label className="field" htmlFor="pl-cluster">{t('pools.cluster')}</label>
          <select id="pl-cluster" className="input" value={form.cluster_id ?? ''}
            onChange={(e) => set({ cluster_id: e.target.value })}>
            {clusters.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
      </div>
      <fieldset>
        <legend className="field">{t('pools.purposes')}</legend>
        <div className="flex flex-wrap gap-3">
          {PURPOSES.map((p) => (
            <label key={p} className="inline-flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={(form.purposes ?? []).includes(p)}
                onChange={(e) => set({
                  purposes: e.target.checked
                    ? [...(form.purposes ?? []), p]
                    : (form.purposes ?? []).filter((x) => x !== p),
                })} />
              {t(`pools.purpose.${p}`)}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-3">
        {numField('pl-cpu', 'cpu', t('pools.cpu'))}
        {numField('pl-mem', 'memory_gb', t('pools.memory'))}
        {numField('pl-gpu', 'gpu_count', t('pools.gpus'))}
      </div>
      {(form.gpu_count ?? 0) > 0 && (
        <div>
          <label className="field" htmlFor="pl-gtype">{t('pools.gpuType')}</label>
          <input id="pl-gtype" className="input" maxLength={64} value={form.gpu_type ?? ''}
            onChange={(e) => set({ gpu_type: e.target.value })} />
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        {numField('pl-min', 'min_nodes', t('pools.minNodes'))}
        {numField('pl-max', 'max_nodes', t('pools.maxNodes'))}
        <div>
          <label className="field" htmlFor="pl-idle">
            <WithHelp id="workspace.poolScaleToZero">{t('pools.idleMinutes')}</WithHelp>
          </label>
          <input id="pl-idle" className="input" type="number" min={0}
            value={Math.round((form.idle_seconds ?? 600) / 60)}
            onChange={(e) => set({ idle_seconds: Math.max(0, (num(e.target.value) ?? 0) * 60) })} />
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="inline-flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={!!form.spot}
            onChange={(e) => set({ spot: e.target.checked, spot_provider: e.target.checked ? 'generic' : null })} />
          <WithHelp id="workspace.poolSpot">{t('pools.spot')}</WithHelp>
        </label>
        {form.spot && (
          <div>
            <label className="field" htmlFor="pl-prov">{t('pools.spotProvider')}</label>
            <select id="pl-prov" className="input" value={form.spot_provider ?? 'generic'}
              onChange={(e) => set({ spot_provider: e.target.value as ComputePool['spot_provider'] })}>
              {(['gke', 'eks', 'aks', 'generic'] as const).map((p) => (
                <option key={p} value={p}>{t(`pools.provider.${p}`)}</option>
              ))}
            </select>
          </div>
        )}
      </div>
      {create.error && <PlanLimitNotice error={create.error} workspaceId={wsId} fallback={errorMessage(create.error)} />}
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-ghost" onClick={onDone}>{t('actions.cancel', { ns: 'common' })}</button>
        <button type="submit" className="btn-primary" disabled={create.isPending || !form.name?.trim() || !form.cluster_id}>
          {t('pools.poolCreate')}
        </button>
      </div>
    </form>
  );
}

function PoolDetails({ wsId, pool }: { wsId: string; pool: ComputePool }) {
  const { t } = useTranslation('settings');
  const nodes = useQuery({
    queryKey: ['compute-nodes', wsId, pool.id],
    queryFn: () => computePoolsApi.nodes(wsId, pool.id),
    refetchInterval: 15_000,
  });
  const queue = useQuery({
    queryKey: ['compute-queue', wsId, pool.id],
    queryFn: () => computePoolsApi.queue(wsId, pool.id),
    refetchInterval: 15_000,
  });
  return (
    <div className="mt-3 grid gap-4 border-t border-ink-200 pt-3 dark:border-ink-700 lg:grid-cols-2">
      <section aria-label={t('pools.nodes')}>
        <h4 className="text-xs font-medium uppercase text-ink-500">{t('pools.nodes')}</h4>
        {(nodes.data ?? []).length === 0 && <p className="hint">{t('pools.noNodes')}</p>}
        <ul className="mt-1 space-y-1 text-xs">
          {(nodes.data ?? []).map((n) => (
            <li key={n.id} className="flex justify-between gap-2">
              <span className="font-mono" data-i18n-ignore>{n.k8s_name}</span>
              <span>{t(`pools.nodeStatus.${n.status}`)}{n.spot ? ` · ${t('pools.spotShort')}` : ''}</span>
            </li>
          ))}
        </ul>
      </section>
      <section aria-label={t('pools.queue')}>
        <h4 className="text-xs font-medium uppercase text-ink-500">{t('pools.queue')}</h4>
        {(queue.data ?? []).length === 0 && <p className="hint">{t('pools.queueEmpty')}</p>}
        <ul className="mt-1 space-y-1 text-xs">
          {(queue.data ?? []).map((q) => (
            <li key={q.job_id} className="flex justify-between gap-2">
              <span>
                {q.project_name ?? q.project_id ?? '—'} · {t(`pools.priority.${q.priority}`)}
                {q.gang_size > 1 ? ` · ${t('pools.gang', { count: q.gang_size })}` : ''}
              </span>
              <span className="text-ink-500">
                {q.wait && (WAIT_KEYS as readonly string[]).includes(q.wait)
                  ? t(`pools.wait.${q.wait as (typeof WAIT_KEYS)[number]}`)
                  : t('pools.wait.starting')}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function PoolRow({ wsId, pool, clusterName, onDelete }: { wsId: string; pool: ComputePool; clusterName: string; onDelete: () => void }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ['compute-overview', wsId] });
  const toggle = useMutation({
    mutationFn: () => computePoolsApi.updatePool(wsId, pool.id, { enabled: !pool.enabled }),
    onSuccess: refresh,
  });
  const scaleDown = useMutation({ mutationFn: () => computePoolsApi.scaleDown(wsId, pool.id), onSuccess: refresh });
  const err = toggle.error ?? scaleDown.error;
  return (
    <li className="card">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Boxes size={14} aria-hidden className="text-ink-500" />
            <span className="font-medium text-ink-900 dark:text-ink-50">{pool.name}</span>
            {!pool.enabled && <span className="pill-neutral">{t('pools.off')}</span>}
            {pool.spot && <span className="pill-accent">{t('pools.spotShort')}</span>}
            {pool.gpu_count > 0 && (
              <span className="pill-accent">{t('pools.gpuPill', { count: pool.gpu_count, type: pool.gpu_type ?? '' })}</span>
            )}
          </div>
          <p className="text-xs text-ink-600 dark:text-ink-300">
            {t('pools.poolLine', { cluster: clusterName, cpu: pool.cpu, memory: pool.memory_gb, min: pool.min_nodes, max: pool.max_nodes })}
          </p>
          <p className="text-xs text-ink-600 dark:text-ink-300">
            {pool.purposes.map((p) => t(`pools.purpose.${p}`)).join(' · ')}
            {' · '}
            {t('pools.activeLine', { nodes: pool.nodes_active, queued: pool.queued })}
          </p>
          {err && <p className="error text-xs">{errorMessage(err)}</p>}
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <button type="button" className="btn-ghost text-xs" aria-expanded={open} onClick={() => setOpen(!open)}>
            <Activity size={13} aria-hidden /> {open ? t('pools.hide') : t('pools.details')}
          </button>
          <button type="button" className="btn-ghost text-xs" onClick={() => scaleDown.mutate()} disabled={scaleDown.isPending}>
            {t('pools.scaleDown')}
          </button>
          <button type="button" className="btn-ghost text-xs" onClick={() => toggle.mutate()} disabled={toggle.isPending}>
            {pool.enabled ? t('pools.turnOff') : t('pools.turnOn')}
          </button>
          <button type="button" className="btn-ghost text-xs" onClick={onDelete}>
            <Trash2 size={13} aria-hidden /> {t('pools.remove')}
          </button>
        </div>
      </div>
      {open && <PoolDetails wsId={wsId} pool={pool} />}
    </li>
  );
}

// ------------------------------------------------------------------ quotas

function QuotaEditor({ row, onDone }: { row: ComputeProjectUsage; onDone: () => void }) {
  const { t } = useTranslation('settings');
  const q = row.quota;
  const [form, setForm] = useState<ProjectComputeQuotaWrite>({
    priority: q.priority,
    max_cpu: q.max_cpu,
    max_memory_gb: q.max_memory_gb,
    max_gpus: q.max_gpus,
    max_concurrent_jobs: q.max_concurrent_jobs,
    trial_cpu: q.trial_cpu,
    trial_memory_gb: q.trial_memory_gb,
    max_concurrent_trials: q.max_concurrent_trials,
  });
  const save = useMutation({ mutationFn: () => computePoolsApi.putQuota(row.project_id, form), onSuccess: onDone });
  const reset = useMutation({ mutationFn: () => computePoolsApi.deleteQuota(row.project_id), onSuccess: onDone });
  const fields: Array<[keyof ProjectComputeQuotaWrite, string]> = [
    ['max_cpu', t('pools.q.maxCpu')],
    ['max_memory_gb', t('pools.q.maxMemory')],
    ['max_gpus', t('pools.q.maxGpus')],
    ['max_concurrent_jobs', t('pools.q.maxJobs')],
    ['trial_cpu', t('pools.q.trialCpu')],
    ['trial_memory_gb', t('pools.q.trialMemory')],
    ['max_concurrent_trials', t('pools.q.maxTrials')],
  ];
  return (
    <form
      className="mt-2 space-y-3 rounded border border-ink-200 p-3 dark:border-ink-700"
      aria-label={t('pools.quotaEdit', { project: row.project_name })}
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-4">
        <div>
          <label className="field" htmlFor={`q-prio-${row.project_id}`}>{t('pools.q.priority')}</label>
          <select id={`q-prio-${row.project_id}`} className="input" value={form.priority}
            onChange={(e) => setForm({ ...form, priority: e.target.value as ComputePriority })}>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>{t(`pools.priority.${p}`)}</option>
            ))}
          </select>
        </div>
        {fields.map(([key, label]) => (
          <div key={key}>
            <label className="field" htmlFor={`q-${key}-${row.project_id}`}>{label}</label>
            <input id={`q-${key}-${row.project_id}`} className="input" type="number" min={0} step="any"
              placeholder={t('pools.q.none')} value={(form[key] as number | null) ?? ''}
              onChange={(e) => setForm({ ...form, [key]: num(e.target.value) })} />
          </div>
        ))}
      </div>
      <p className="hint">
        <WithHelp id="workspace.trialLimits">{t('pools.trialHint')}</WithHelp>
      </p>
      {(save.error || reset.error) && <p className="error text-xs">{errorMessage(save.error ?? reset.error)}</p>}
      <div className="flex justify-end gap-2">
        {!q.is_default && (
          <button type="button" className="btn-ghost" onClick={() => reset.mutate()} disabled={reset.isPending}>
            {t('pools.quotaReset')}
          </button>
        )}
        <button type="button" className="btn-ghost" onClick={onDone}>{t('actions.cancel', { ns: 'common' })}</button>
        <button type="submit" className="btn-primary" disabled={save.isPending}>{t('pools.quotaSave')}</button>
      </div>
    </form>
  );
}

function QuotaTable({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const usage = useQuery({ queryKey: ['compute-usage', wsId], queryFn: () => computePoolsApi.usage(wsId), refetchInterval: 20_000 });
  const [editing, setEditing] = useState<string | null>(null);
  const rows = usage.data?.projects ?? [];
  return (
    <section aria-label={t('pools.quotasTitle')} className="space-y-2">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        <Gauge size={14} aria-hidden />
        <WithHelp id="workspace.projectQuota">{t('pools.quotasTitle')}</WithHelp>
      </h3>
      {usage.data && (
        <Meter label={t('pools.nodesRunning')} used={usage.data.nodes_active} max={usage.data.max_pool_nodes} />
      )}
      {usage.error && <p className="error">{errorMessage(usage.error)}</p>}
      {usage.data && rows.length === 0 && <p className="hint">{t('pools.noProjects')}</p>}
      <ul className="space-y-2">
        {rows.map((r) => (
          <li key={r.project_id} className="card">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <span className="font-medium text-ink-900 dark:text-ink-50">{r.project_name}</span>
                <span className="ml-2 pill-neutral">{t(`pools.priority.${r.quota.priority}`)}</span>
                {r.queued > 0 && <span className="ml-2 pill-accent">{t('pools.queuedPill', { count: r.queued })}</span>}
              </div>
              <div className="flex flex-wrap items-center gap-4">
                <Meter label={t('pools.u.cpu')} used={r.usage.cpu} max={r.quota.max_cpu} />
                <Meter label={t('pools.u.memory')} used={r.usage.memory_gb} max={r.quota.max_memory_gb} unit="GB" />
                <Meter label={t('pools.u.gpus')} used={r.usage.gpus} max={r.quota.max_gpus} />
                <Meter label={t('pools.u.trials')} used={r.usage.local_trials} max={r.quota.max_concurrent_trials} />
                <span className="text-xs text-ink-500">{t('pools.gpuHours', { hours: r.usage.gpu_hours_month })}</span>
                <button type="button" className="btn-ghost text-xs" onClick={() => setEditing(editing === r.project_id ? null : r.project_id)}>
                  {t('pools.quotaEditButton')}
                </button>
              </div>
            </div>
            {editing === r.project_id && (
              <QuotaEditor
                row={r}
                onDone={() => {
                  setEditing(null);
                  void qc.invalidateQueries({ queryKey: ['compute-usage', wsId] });
                }}
              />
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

// ------------------------------------------------------------------ page

export function ComputePools() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const overview = useQuery({
    queryKey: ['compute-overview', wsId],
    queryFn: () => computePoolsApi.overview(wsId),
    enabled: !!wsId,
    refetchInterval: 15_000,
  });
  const [adding, setAdding] = useState<'cluster' | 'pool' | null>(null);
  const [delCluster, setDelCluster] = useState<ComputeCluster | null>(null);
  const [delPool, setDelPool] = useState<ComputePool | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ['compute-overview', wsId] });
  const removeCluster = useMutation({
    mutationFn: (id: string) => computePoolsApi.deleteCluster(wsId, id),
    onSuccess: () => {
      setDelCluster(null);
      void refresh();
    },
  });
  const removePool = useMutation({
    mutationFn: (id: string) => computePoolsApi.deletePool(wsId, id),
    onSuccess: () => {
      setDelPool(null);
      void refresh();
    },
  });
  const data = overview.data;
  const clusters = data?.clusters ?? [];
  const pools = data?.pools ?? [];
  const names = Object.fromEntries(clusters.map((c) => [c.id, c.name]));
  return (
    <div className="space-y-6" data-testid="compute-pools">
      <div>
        <h2 className="text-base font-semibold text-ink-900 dark:text-ink-50">
          <WithHelp id="workspace.computePools">{t('pools.title')}</WithHelp>
        </h2>
        <p className="hint mt-1 max-w-2xl">{t('pools.subtitle')}</p>
        {data && !data.server.api_url_configured && <p className="hint mt-1 text-amber-600">{t('pools.noApiUrl')}</p>}
      </div>
      {overview.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {overview.error && <p className="error">{errorMessage(overview.error)}</p>}

      <section aria-label={t('pools.clustersTitle')} className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('pools.clustersTitle')}</h3>
          <button type="button" className="btn-secondary text-xs" onClick={() => setAdding('cluster')}>
            <Plus size={13} aria-hidden /> {t('pools.clusterAdd')}
          </button>
        </div>
        {adding === 'cluster' && (
          <ClusterForm
            wsId={wsId}
            inClusterAllowed={!!data?.server.in_cluster_allowed}
            onDone={() => {
              setAdding(null);
              void refresh();
            }}
          />
        )}
        {data && clusters.length === 0 && adding !== 'cluster' && <div className="card text-sm text-ink-500">{t('pools.noClusters')}</div>}
        <ul className="space-y-2">
          {clusters.map((c) => (
            <ClusterRow key={c.id} wsId={wsId} c={c} onDelete={() => { removeCluster.reset(); setDelCluster(c); }} />
          ))}
        </ul>
      </section>

      <section aria-label={t('pools.poolsTitle')} className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('pools.poolsTitle')}</h3>
          <button type="button" className="btn-secondary text-xs" disabled={clusters.length === 0} onClick={() => setAdding('pool')}>
            <Plus size={13} aria-hidden /> {t('pools.poolAdd')}
          </button>
        </div>
        {adding === 'pool' && clusters.length > 0 && (
          <PoolForm
            wsId={wsId}
            clusters={clusters}
            onDone={() => {
              setAdding(null);
              void refresh();
            }}
          />
        )}
        {data && pools.length === 0 && adding !== 'pool' && <div className="card text-sm text-ink-500">{t('pools.noPools')}</div>}
        <ul className="space-y-2">
          {pools.map((p) => (
            <PoolRow key={p.id} wsId={wsId} pool={p} clusterName={names[p.cluster_id] ?? ''} onDelete={() => { removePool.reset(); setDelPool(p); }} />
          ))}
        </ul>
      </section>

      <QuotaTable wsId={wsId} />

      <ConfirmDialog
        open={!!delCluster}
        title={t('pools.removeClusterTitle')}
        body={t('pools.removeClusterConfirm', { name: delCluster?.name ?? '' })}
        confirmLabel={t('pools.remove')}
        pending={removeCluster.isPending}
        error={removeCluster.error ? errorMessage(removeCluster.error) : undefined}
        onConfirm={() => delCluster && removeCluster.mutate(delCluster.id)}
        onClose={() => setDelCluster(null)}
      />
      <ConfirmDialog
        open={!!delPool}
        title={t('pools.removePoolTitle')}
        body={t('pools.removePoolConfirm', { name: delPool?.name ?? '' })}
        confirmLabel={t('pools.remove')}
        pending={removePool.isPending}
        error={removePool.error ? errorMessage(removePool.error) : undefined}
        onConfirm={() => delPool && removePool.mutate(delPool.id)}
        onClose={() => setDelPool(null)}
      />
    </div>
  );
}
