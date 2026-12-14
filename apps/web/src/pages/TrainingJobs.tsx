/**
 * /workspaces/:wsId/projects/:projectId/training-jobs — training jobs of the
 * project (your own code on your machines), newest first, with their status,
 * GPU hours and a link to each job. Refreshes while a job is waiting or running.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Cpu, Plus } from 'lucide-react';
import { trainingJobsApi, TRAINING_JOB_STATUSES, FINISHED_STATUSES, type TrainingJob } from '@/api/training';
import { PageHeader } from '@/components/ui/PageHeader';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { useUrlState } from '@/nav/useUrlState';
import { formatDateTime, formatFixed } from '@/i18n/format';

function SourceCell({ job }: { job: TrainingJob }) {
  const { t } = useTranslation('training');
  return job.source.kind === 'git' ? (
    <span className="font-mono text-xs">{t('jobs.sourceGit', { ref: job.source.ref })}</span>
  ) : (
    <span className="text-xs">{t('jobs.sourceUpload')}</span>
  );
}

export function TrainingJobs() {
  const { t } = useTranslation('training');
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const { params, patch } = useUrlState();
  const statusParam = params.get('status') ?? '';
  const status = (TRAINING_JOB_STATUSES as readonly string[]).includes(statusParam) ? statusParam : '';
  const { canWrite } = useWorkspaceAccess(wsId);
  const base = `/workspaces/${wsId}/projects/${projectId}/training-jobs`;

  const list = useQuery({
    queryKey: ['training-jobs', wsId, projectId, status],
    queryFn: () => trainingJobsApi.list(wsId, { project_id: projectId, status }),
    enabled: !!wsId && !!projectId,
    // Waiting and running jobs change on their own: look again while any is live.
    refetchInterval: (q) => ((q.state.data ?? []).some((j) => !FINISHED_STATUSES.has(j.status)) ? 5000 : false),
  });
  const rows = list.data ?? [];
  const newJob = canWrite ? { label: t('jobs.new'), icon: Plus, to: `${base}/new` } : undefined;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('jobs.title')}
        meta={
          <>
            {t('jobs.subtitle')} <HelpTip id="training.trainingJob" />
          </>
        }
        primary={newJob}
      />

      <HelpLabel help="runs.trialStatus" label={<span className="muted small">{t('jobs.filterStatus')}</span>} className="field max-w-xs">
        
        <select className="input" value={status} onChange={(e) => patch({ status: e.target.value })}>
          <option value="">{t('jobs.allStatuses')}</option>
          {TRAINING_JOB_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`runStatus.${s}`, { ns: 'runs' })}
            </option>
          ))}
        </select>
      </HelpLabel>

      {list.isLoading && <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}
      {list.isError && <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && rows.length === 0 && (
        <EmptyState
          icon={Cpu}
          title={t('jobs.emptyTitle')}
          description={t('jobs.emptyBody')}
          action={newJob ? { label: newJob.label, icon: Plus, to: newJob.to } : undefined}
        />
      )}
      {rows.length > 0 && (
        <section aria-label={t('jobs.listLabel')} className="card overflow-hidden p-0">
          <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-ink-50 text-left text-xs text-ink-500 dark:bg-ink-950 dark:text-ink-400">
                <tr>
                  <th className="px-4 py-2 font-medium">{t('jobs.columns.name')}</th>
                  <th className="px-4 py-2 font-medium">{t('jobs.columns.status')}</th>
                  <th className="px-4 py-2 font-medium">{t('jobs.columns.source')}</th>
                  <th className="px-4 py-2 text-right font-medium">
                    <WithHelp id="training.gpuHours">{t('jobs.columns.gpuHours')}</WithHelp>
                  </th>
                  <th className="px-4 py-2 font-medium">{t('jobs.columns.created')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100 dark:divide-ink-800">
                {rows.map((j) => (
                  <tr key={j.id} className="hover:bg-ink-50 dark:hover:bg-ink-800/40">
                    <td className="px-4 py-2.5">
                      <Link
                        to={`${base}/${j.id}`}
                        className="font-medium text-accent-700 hover:underline dark:text-accent-300"
                      >
                        {j.name}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5">
                      <RunStatusPill status={j.status} />
                    </td>
                    <td className="px-4 py-2.5 text-ink-600 dark:text-ink-300">
                      <SourceCell job={j} />
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums text-ink-700 dark:text-ink-200">
                      {t('jobs.hours', { value: formatFixed(j.gpu_hours, 1) })}
                    </td>
                    <td className="px-4 py-2.5 text-ink-600 dark:text-ink-300">{formatDateTime(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
