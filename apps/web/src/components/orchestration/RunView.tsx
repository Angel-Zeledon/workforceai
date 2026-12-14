import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorMessage, localizeCode } from '@/api/errors';
import { orchestrationApi } from '@/api/endpoints';
import {
  ACTIVE_RUN_STATUSES,
  type OrchRun,
  type OrchStepRun,
  type PipelineStep,
  type RunStatus,
  type StepStatus,
} from '@/api/orchestrationTypes';
import { StatusChip } from '@/components/deploy/StatusChip';
import { formatDateTime } from '@/i18n/format';
import { DagCanvas } from './DagCanvas';
import { foldStatus, statusTone } from './graph';
import { usePt } from './usePt';
import { Link, useParams } from 'react-router-dom';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

// eslint-disable-next-line react-refresh/only-export-components
export function runTone(status: RunStatus) {
  if (status === 'succeeded') return 'success' as const;
  if (status === 'failed') return 'danger' as const;
  if (status === 'running') return 'accent' as const;
  if (status === 'waiting') return 'warn' as const;
  return 'neutral' as const;
}

export function RunStatusChip({ status }: { status: RunStatus }) {
  const { t } = usePt();
  return <StatusChip tone={runTone(status)}>{t(`pipelines.runStatus.${status}`)}</StatusChip>;
}

/** The steps to draw: the run's own snapshot, else rebuilt from its step runs. */
// eslint-disable-next-line react-refresh/only-export-components
export function stepsOfRun(run: OrchRun): PipelineStep[] {
  if (run.spec?.steps?.length) return run.spec.steps;
  const seen = new Map<string, PipelineStep>();
  for (const s of run.steps ?? []) {
    if (!seen.has(s.base_id)) {
      seen.set(s.base_id, { id: s.base_id, type: s.type, needs: s.depends_on ?? [], params: {} });
    }
  }
  return [...seen.values()];
}

// eslint-disable-next-line react-refresh/only-export-components
export function statusByBase(steps: readonly OrchStepRun[] | undefined): Record<string, StepStatus | undefined> {
  const groups = new Map<string, StepStatus[]>();
  for (const s of steps ?? []) groups.set(s.base_id, [...(groups.get(s.base_id) ?? []), s.status]);
  const out: Record<string, StepStatus | undefined> = {};
  for (const [k, v] of groups) out[k] = foldStatus(v);
  return out;
}

function duration(ms: number | null): string {
  if (ms == null) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export interface RunViewProps {
  runId: string;
  canWrite: boolean;
  onOpenRun?: (id: string) => void;
}

export function RunView({ runId, canWrite, onOpenRun }: RunViewProps) {
  const { t } = usePt();
  const { wsId } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const run = useQuery({
    queryKey: ['orch-run', runId],
    queryFn: () => orchestrationApi.getRun(runId),
    refetchInterval: (q) => (q.state.data && ACTIVE_RUN_STATUSES.includes(q.state.data.status) ? 3000 : false),
  });
  const data = run.data;
  const steps = useMemo(() => (data ? stepsOfRun(data) : []), [data]);
  const statuses = useMemo(() => statusByBase(data?.steps), [data]);
  const instances = (data?.steps ?? []).filter((s) => s.base_id === selected);
  const [instanceKey, setInstanceKey] = useState<string | null>(null);
  const current: OrchStepRun | undefined = instances.find((s) => s.key === instanceKey) ?? instances[0];
  const logs = useQuery({
    queryKey: ['orch-logs', runId, current?.key],
    queryFn: () => orchestrationApi.stepLogs(runId, current!.key),
    enabled: !!current,
    refetchInterval: current?.status === 'running' ? 3000 : false,
  });
  const cancel = useMutation({
    mutationFn: () => orchestrationApi.cancelRun(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['orch-run', runId] }),
    onError: (e) => setNotice(errorMessage(e)),
  });
  const rerun = useMutation({
    mutationFn: (from?: string) => orchestrationApi.rerun(runId, from ? { from_step: from } : {}),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['orch-runs'] });
      onOpenRun?.(r.id);
    },
    onError: (e) => setNotice(errorMessage(e)),
  });

  if (run.isLoading) return <p className="muted">{t('pipelines.loading')}</p>;
  if (run.error || !data) return <ErrorBanner error={run.error} />;
  const active = ACTIVE_RUN_STATUSES.includes(data.status);
  const failedBase = (data.steps ?? []).find((s) => s.status === 'failed')?.base_id;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <RunStatusChip status={data.status} />
        <span className="muted small">
          {t('pipelines.runs.version', { version: data.version })} · {t(`pipelines.triggerKinds.${data.trigger_kind}`, { defaultValue: data.trigger_kind })}
          {data.started_at ? ` · ${formatDateTime(data.started_at)}` : ''}
        </span>
        {data.rerun_of && (
          <button type="button" className="link small" onClick={() => onOpenRun?.(data.rerun_of as string)}>
            {t('pipelines.runs.rerunOf')}
          </button>
        )}
        <span className="flex-1" />
        {canWrite && active && (
          <button type="button" className="btn-secondary" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            {t('pipelines.runs.cancel')}
          </button>
        )}
        {canWrite && !active && (
          <button type="button" className="btn-secondary" disabled={rerun.isPending} onClick={() => rerun.mutate(undefined)}>
            {failedBase ? t('pipelines.runs.rerunFailed') : t('pipelines.runs.rerunAll')}
          </button>
        )}
      </div>
      {data.error && <p role="alert" className="text-danger-600">{data.error}</p>}
      {notice && <p role="alert" className="text-danger-600">{notice}</p>}

      <DagCanvas steps={steps} readOnly statusById={statuses} selectedId={selected} onSelect={(id) => { setSelected(id); setInstanceKey(null); }} />

      {selected && current && (
        <section className="card space-y-3" aria-label={t('pipelines.runs.stepDetail', { id: selected })}>
          <header className="flex flex-wrap items-center gap-2">
            <h3 className="m-0 text-base font-semibold">{selected}</h3>
            <StatusChip tone={statusTone(current.status)}>{t(`pipelines.stepStatus.${current.status}`)}</StatusChip>
            {current.cache_hit && <span className="pill">{t('pipelines.runs.cacheHit')}</span>}
            <span className="muted small">
              {t('pipelines.runs.attempt', { n: current.attempt })} · {duration(current.duration_ms)}
            </span>
            <span className="flex-1" />
            {canWrite && !active && (
              <button type="button" className="btn-secondary" disabled={rerun.isPending} onClick={() => rerun.mutate(selected)}>
                {t('pipelines.runs.rerunFromHere')}
              </button>
            )}
          </header>
          {instances.length > 1 && (
            <label className="field flex flex-col">
              <span className="muted small">{t('pipelines.runs.instance')}</span>
              <select className="input" value={current.key} onChange={(e) => setInstanceKey(e.target.value)}>
                {instances.map((s) => (
                  <option key={s.key} value={s.key}>
                    {s.key} — {t(`pipelines.stepStatus.${s.status}`)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(current.error || current.error_code) && (
            <p role="alert" className="m-0 text-danger-600">
              {localizeCode(current.error_code, current.error_params, current.error)}
            </p>
          )}
          {current.artifacts?.length > 0 && (
            <div>
              <h4 className="m-0 mb-1 text-sm font-semibold">{t('pipelines.runs.artifacts')}</h4>
              <ul className="m-0 list-none space-y-0.5 p-0 text-sm">
                {current.artifacts.map((a) => (
                  <li key={`${a.kind}:${a.id}`}>
                    <span className="pill mr-2">{a.kind}</span>
                    {a.label ?? a.id}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <KeptDataset output={current.output} wsId={wsId} />
          <div>
            <h4 className="m-0 mb-1 text-sm font-semibold">{t('pipelines.runs.output')}</h4>
            <pre className="m-0 max-h-60 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900">
              {current.output == null ? '—' : JSON.stringify(current.output, null, 2)}
            </pre>
          </div>
          <div>
            <h4 className="m-0 mb-1 text-sm font-semibold">{t('pipelines.runs.logs')}</h4>
            <pre className="m-0 max-h-60 overflow-auto rounded bg-ink-50 p-2 text-xs dark:bg-ink-900" data-testid="step-logs">
              {logs.data?.logs?.trim() ? logs.data.logs : t('pipelines.runs.noLogs')}
            </pre>
          </div>
        </section>
      )}
    </div>
  );
}

/** The dataset version a Python step kept (DE-8), linked to its profile page. */
function KeptDataset({ output, wsId }: { output: unknown; wsId?: string }) {
  const { t } = usePt();
  const d = (output as { dataset?: { data_source_id?: string; version?: number; rows?: number; status?: string } } | null)
    ?.dataset;
  if (!d?.data_source_id || !wsId) return null;
  return (
    <div>
      <h4 className="m-0 mb-1 text-sm font-semibold">{t('pipelines.runs.datasetKept')}</h4>
      <Link className="text-sm underline" to={`/workspaces/${wsId}/datasets/${d.data_source_id}/profile`}>
        {t('pipelines.runs.datasetVersion', {
          id: d.data_source_id.slice(0, 8),
          version: d.version ?? 1,
          rows: d.rows ?? 0,
          status: d.status ?? '',
        })}
      </Link>
    </div>
  );
}
