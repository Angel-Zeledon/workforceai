/**
 * /workspaces/:wsId/projects/:projectId/training-jobs/:jobId — one training
 * job: its status (refreshed while it runs), cancel / run again, why it
 * failed, the machines it runs on, its live logs, and links to what it made
 * (the run with its metrics, the model package and the registry version).
 */
import { useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { BarChart3, Boxes, Package, RotateCcw, Square } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { FINISHED_STATUSES, trainingJobsApi, type TrainingJob } from '@/api/training';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { CodeBox } from '@/components/ui/CodeBox';
import { CopyField } from '@/components/deploy/CopyField';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { NodeLogFilter } from '@/components/training/NodeLogFilter';
import { TrainingLogsPanel } from '@/components/training/TrainingLogsPanel';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { EMPTY_VALUE, formatDateTime, formatFixed, formatInteger } from '@/i18n/format';

const LINK = 'inline-flex items-center gap-1.5 font-medium text-accent-700 hover:underline dark:text-accent-300';

function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="grid gap-1 py-2 sm:grid-cols-[12rem_1fr] sm:gap-4">
      <dt className="text-xs font-medium text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="min-w-0 text-sm text-ink-800 dark:text-ink-100">{children}</dd>
    </div>
  );
}

function Setup({ job }: { job: TrainingJob }) {
  const { t } = useTranslation('training');
  const hp = Object.entries(job.hyperparameters);
  const r = job.resources;
  return (
    <section className="card" aria-labelledby="tj-setup">
      <h2 id="tj-setup" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('detail.setup')}
      </h2>
      <dl className="mt-2 divide-y divide-ink-100 dark:divide-ink-800">
        <Row label={t('detail.source')}>
          {job.source.kind === 'git' ? (
            <span className="font-mono text-xs" data-i18n-ignore>
              {job.source.ref}
              {job.source.subdir ? ` · ${job.source.subdir}` : ''}
            </span>
          ) : (
            t('jobs.sourceUpload')
          )}
        </Row>
        <Row label={t('detail.command')}>
          <CodeBox compact raw>
            {job.command}
          </CodeBox>
        </Row>
        <Row label={t('detail.environment')}>
          {job.environment
            ? t('form.environmentOption', {
                name: job.environment.name,
                version: job.environment.version,
                kind: t(`env.kinds.${job.environment.kind}`),
              })
            : t('detail.noEnvironment')}
        </Row>
        <Row label={<WithHelp id="training.imageDigest">{t('detail.image')}</WithHelp>}>
          {job.image ? (
            <div className="space-y-1" data-testid="job-image">
              <span className="font-mono text-xs" data-i18n-ignore title={job.image.digest}>
                {job.image.ref ? `${job.image.ref} · ` : ''}
                {job.image.digest.slice(0, 19)}
              </span>
              {job.image.source ? (
                <span className="ml-2 text-xs text-ink-500">{t(`env.builds.sources.${job.image.source}`)}</span>
              ) : null}
              <CopyField label={t('env.builds.digest')} value={job.image.digest} />
            </div>
          ) : (
            t('detail.imageNone')
          )}
        </Row>
        <Row label={t('detail.inputs')}>
          {job.inputs.length ? (
            <span className="font-mono text-xs" data-i18n-ignore>
              {job.inputs.map((i) => `${i.name}.csv`).join(', ')}
            </span>
          ) : (
            t('detail.none')
          )}
        </Row>
        <Row label={t('detail.hyperparameters')}>
          {hp.length ? (
            <span className="font-mono text-xs" data-i18n-ignore>
              {hp.map(([k, v]) => `${k}=${String(v)}`).join('  ')}
            </span>
          ) : (
            t('detail.none')
          )}
        </Row>
        <Row label={t('detail.resources')}>
          {t('detail.resourcesValue', {
            cpu: r.cpu ?? t('form.anyValue'),
            memory: r.memory_gb ?? t('form.anyValue'),
            gpus: r.gpu_count,
          })}
          {r.gpu_type ? ` · ${r.gpu_type}` : ''}
        </Row>
        {job.distribution.kind === 'torchrun' && (
          <Row label={t('detail.distribution')}>
            {t('detail.distributionValue', {
              nodes: job.distribution.nodes,
              processes: job.distribution.processes_per_node,
            })}
          </Row>
        )}
        <Row label={t('detail.timeout')}>
          {t('detail.timeoutValue', { minutes: formatInteger(Math.round(job.timeout_seconds / 60)) })}
        </Row>
      </dl>
    </section>
  );
}

export function TrainingJobDetail() {
  const { t } = useTranslation('training');
  const { wsId = '', projectId = '', jobId = '' } = useParams<{ wsId: string; projectId: string; jobId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [logNode, setLogNode] = useState<number | null>(null);
  const base = `/workspaces/${wsId}/projects/${projectId}/training-jobs`;

  const job = useQuery({
    queryKey: ['training-job', jobId],
    queryFn: () => trainingJobsApi.get(jobId),
    enabled: !!jobId,
    refetchInterval: (q) => (q.state.data && FINISHED_STATUSES.has(q.state.data.status) ? false : 3000),
  });
  const cancel = useMutation({
    mutationFn: () => trainingJobsApi.cancel(jobId),
    onSuccess: (j) => {
      setConfirmCancel(false);
      qc.setQueryData(['training-job', jobId], j);
      void qc.invalidateQueries({ queryKey: ['training-jobs', wsId] });
    },
  });
  const retry = useMutation({
    mutationFn: () => trainingJobsApi.retry(jobId),
    onSuccess: (j) => {
      void qc.invalidateQueries({ queryKey: ['training-jobs', wsId] });
      navigate(`${base}/${j.id}`);
    },
  });

  if (job.isLoading) return <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>;
  if (job.isError || !job.data) return <RetryErrorCard error={job.error} onRetry={() => void job.refetch()} />;
  const j = job.data;
  const finished = FINISHED_STATUSES.has(j.status);
  const failure = j.status === 'failed' ? (localizeCode(j.error_code, null, j.error) ?? t('detail.noReason')) : null;
  const hasResults = !!(j.tracking_run_id || j.package_id || j.registered_model_id);

  return (
    <div className="space-y-6">
      <PageHeader
        title={j.name}
        status={<RunStatusPill status={j.status} />}
        meta={
          <>
            <span>{t('detail.created', { date: formatDateTime(j.created_at) })}</span>
            <span>{t('detail.attempt', { n: j.attempt, max: j.max_retries + 1 })}</span>
            <span>
              <WithHelp id="training.gpuHours">{t('detail.gpuHours', { value: formatFixed(j.gpu_hours, 1) })}</WithHelp>
            </span>
            {j.retry_of ? (
              <Link to={`${base}/${j.retry_of}`} className={LINK}>
                {t('detail.retryOf')}
              </Link>
            ) : null}
          </>
        }
        actions={
          canWrite ? (
            <>
              {!finished && (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => {
                    cancel.reset();
                    setConfirmCancel(true);
                  }}
                >
                  <Square size={14} aria-hidden /> {t('detail.cancel')}
                </button>
              )}
              {finished && j.status !== 'succeeded' && (
                <button
                  type="button"
                  className="btn-primary"
                  disabled={retry.isPending}
                  onClick={() => retry.mutate()}
                >
                  <RotateCcw size={14} aria-hidden /> {t('detail.retry')}
                </button>
              )}
            </>
          ) : undefined
        }
      />

      {retry.error ? <PlanLimitNotice error={retry.error} workspaceId={wsId} /> : null}

      {failure ? (
        <div
          role="alert"
          className="rounded-xl border border-danger-200 bg-danger-50 px-4 py-3 text-sm text-danger-800 dark:border-danger-500/30 dark:bg-danger-500/10 dark:text-danger-300"
        >
          <p className="font-semibold">{t('detail.failedTitle')}</p>
          <p className="mt-1">{failure}</p>
        </div>
      ) : null}

      <section className="card space-y-2" aria-labelledby="tj-results">
        <h2 id="tj-results" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('detail.results')}
        </h2>
        {hasResults ? (
          <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {j.tracking_run_id && (
              <li className="inline-flex items-center gap-1">
                <Link to={`/runs/${j.tracking_run_id}`} className={LINK}>
                  <BarChart3 size={14} aria-hidden /> {t('detail.trackingRun')}
                </Link>
              </li>
            )}
            {j.package_id && (
              <li>
                <Link to={`/workspaces/${wsId}/model-packages/${j.package_id}`} className={LINK}>
                  <Package size={14} aria-hidden /> {t('detail.package')}
                </Link>
              </li>
            )}
            {j.registered_model_id && (
              <li>
                <Link to={`/workspaces/${wsId}/models/${j.registered_model_id}`} className={LINK}>
                  <Boxes size={14} aria-hidden />{' '}
                  {t('detail.registryVersion', { version: j.registered_model_version ?? EMPTY_VALUE })}
                </Link>
              </li>
            )}
          </ul>
        ) : (
          <p className="hint">{t('detail.noResults')}</p>
        )}
      </section>

      <section className="card space-y-2 p-0" aria-labelledby="tj-nodes">
        <h2 id="tj-nodes" className="px-6 pt-5 text-sm font-semibold text-ink-900 dark:text-ink-50">
          {t('detail.nodes')}
        </h2>
        {j.nodes.length === 0 ? (
          <p className="hint px-6 pb-5">{t('detail.noNodes')}</p>
        ) : (
          <div className="overflow-x-auto table-scroll pb-2">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
                <tr>
                  <th className="px-6 py-2 font-medium">
                    <WithHelp id="training.rank">{t('detail.columns.rank')}</WithHelp>
                  </th>
                  <th className="px-3 py-2 font-medium">{t('detail.columns.agent')}</th>
                  <th className="px-3 py-2 font-medium">{t('detail.columns.status')}</th>
                  <th className="px-3 py-2 font-medium">
                    <WithHelp id="training.exitCode">{t('detail.columns.exitCode')}</WithHelp>
                  </th>
                  <th className="px-3 py-2 font-medium">{t('detail.columns.started')}</th>
                  <th className="px-3 py-2 font-medium">{t('detail.columns.finished')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
                {j.nodes.map((n) => (
                  <tr key={`${n.rank}-${n.job_id}`}>
                    <td className="px-6 py-2 tabular-nums">{n.rank}</td>
                    <td className="px-3 py-2">{n.agent_name ?? EMPTY_VALUE}</td>
                    <td className="px-3 py-2">
                      <RunStatusPill status={n.status} />
                    </td>
                    <td className="px-3 py-2 font-mono tabular-nums">{n.exit_code ?? EMPTY_VALUE}</td>
                    <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{formatDateTime(n.started_at)}</td>
                    <td className="px-3 py-2 text-ink-600 dark:text-ink-300">{formatDateTime(n.finished_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <NodeLogFilter nodes={j.nodes} value={logNode} onChange={setLogNode} />
      <TrainingLogsPanel key={j.id} jobId={j.id} node={logNode} />

      <Setup job={j} />

      <ConfirmDialog
        open={confirmCancel}
        title={t('detail.cancelTitle')}
        body={t('detail.cancelBody')}
        confirmLabel={t('detail.cancel')}
        pending={cancel.isPending}
        error={cancel.error ? errorMessage(cancel.error) : undefined}
        onConfirm={() => cancel.mutate()}
        onClose={() => setConfirmCancel(false)}
      />
    </div>
  );
}
