/**
 * /workspaces/:wsId/orchestration — DAG pipelines of the workspace: the list,
 * every run, and who leads the scheduler.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { orchestrationApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { RunStatusChip } from '@/components/orchestration/RunView';
import { RunsTable } from '@/components/orchestration/RunsTable';
import { starterSpec } from '@/components/orchestration/starter';
import { usePt } from '@/components/orchestration/usePt';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { PageTour } from '@/components/onboarding/PageTour';

type Tab = 'pipelines' | 'runs' | 'scheduler';

export function Orchestration() {
  const { wsId } = useParams<{ wsId: string }>();
  const ws = wsId ?? '';
  const { t } = usePt();
  const nav = useNavigate();
  const qc = useQueryClient();
  const access = useWorkspaceAccess(ws);
  const [tab, setTab] = useState<Tab>('pipelines');
  const [q, setQ] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);

  const list = useQuery({ queryKey: ['orch-pipelines', ws, q], queryFn: () => orchestrationApi.list(ws, { q: q || undefined }) });
  const limits = useQuery({ queryKey: ['orch-limits', ws], queryFn: () => orchestrationApi.limits(ws), retry: false });
  const sched = useQuery({
    queryKey: ['orch-scheduler', ws],
    queryFn: () => orchestrationApi.scheduler(ws),
    enabled: tab === 'scheduler' && access.isAdmin,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () => orchestrationApi.create(ws, { name: name.trim(), spec: starterSpec(name.trim()), source: 'ui' }),
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['orch-pipelines', ws] });
      nav(`/workspaces/${ws}/orchestration/${p.id}`);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <span className="inline-flex items-center gap-1.5">
            {t('pipelines.title')}
            <HelpTip id="workspace.pipelineDag" />
          </span>
        }
        meta={t('pipelines.subtitle')}
        tabs={
          <Tabs
            aria-label={t('pipelines.title')}
            value={tab}
            onChange={setTab}
            tabs={[
              { value: 'pipelines', label: t('pipelines.tabs.pipelines') },
              { value: 'runs', label: t('pipelines.tabs.runs') },
              { value: 'scheduler', label: t('pipelines.tabs.scheduler') },
            ]}
          />
        }
      />
      <PageTour id="orchestration" />
      {tab === 'pipelines' && (
        <section className="space-y-4">
          {access.canWrite && (
            <form
              className="card flex flex-wrap items-end gap-3"
              aria-label={t('pipelines.new')}
              onSubmit={(e) => {
                e.preventDefault();
                if (name.trim()) create.mutate();
              }}
            >
              <label className="field flex flex-col">
                <span className="muted small">{t('pipelines.newName')}</span>
                <input className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
              </label>
              <button type="submit" className="btn-primary" disabled={!name.trim() || create.isPending}>
                {t('pipelines.create')}
              </button>
              {limits.data && (
                <span className="muted small">
                  {t('pipelines.limitsLine', {
                    used: limits.data.pipelines.used,
                    limit: limits.data.pipelines.cap ?? '∞',
                  })}
                </span>
              )}
            </form>
          )}
          {error && <p role="alert" className="text-danger-600">{error}</p>}
          <label className="field inline-flex flex-col">
            <span className="muted small">{t('pipelines.search')}</span>
            <input className="input" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          {list.isLoading && <p className="muted">{t('pipelines.loading')}</p>}
          {list.error && <p role="alert" className="text-danger-600">{errorMessage(list.error)}</p>}
          {!list.isLoading && (list.data?.items ?? []).length === 0 && <p className="muted">{t('pipelines.empty')}</p>}
          <ul className="m-0 grid list-none gap-3 p-0 md:grid-cols-2">
            {(list.data?.items ?? []).map((p) => (
              <li key={p.id} className="card space-y-1">
                <div className="flex items-center gap-2">
                  <Link className="font-semibold" to={`/workspaces/${ws}/orchestration/${p.id}`}>
                    {p.name}
                  </Link>
                  <span className="pill">v{p.current_version}</span>
                  {!p.enabled && <span className="pill">{t('pipelines.disabled')}</span>}
                </div>
                {p.description && <p className="muted small m-0">{p.description}</p>}
                <div className="flex items-center gap-2 small">
                  {p.last_run_status ? <RunStatusChip status={p.last_run_status} /> : <span className="muted">{t('pipelines.neverRun')}</span>}
                  {p.last_run_at && <span className="muted">{formatDateTime(p.last_run_at)}</span>}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
      {tab === 'runs' && (
        <RunsTable workspaceId={ws} onOpen={(runId, pid) => nav(`/workspaces/${ws}/orchestration/${pid}?run=${runId}`)} />
      )}
      {tab === 'scheduler' && (
        <section className="card space-y-2">
          <h2 className="h-section m-0">{t('pipelines.scheduler.title')}</h2>
          <p className="muted small m-0">{t('pipelines.scheduler.help')}</p>
          {!access.isAdmin && <p>{t('pipelines.scheduler.adminOnly')}</p>}
          {sched.error && <p role="alert" className="text-danger-600">{errorMessage(sched.error)}</p>}
          {sched.data && (
            <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="muted">{t('pipelines.scheduler.lock')}</dt>
              <dd className="m-0">{sched.data.enabled ? t('pipelines.scheduler.on') : t('pipelines.scheduler.off')}</dd>
              <dt className="muted">{t('pipelines.scheduler.leader')}</dt>
              <dd className="m-0">
                {sched.data.leader ?? '—'} {sched.data.is_me ? `(${t('pipelines.scheduler.thisServer')})` : ''}
              </dd>
              <dt className="muted">{t('pipelines.scheduler.expires')}</dt>
              <dd className="m-0">{sched.data.expires_at ? formatDateTime(sched.data.expires_at) : '—'}</dd>
            </dl>
          )}
        </section>
      )}
    </div>
  );
}
