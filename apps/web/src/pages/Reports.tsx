/**
 * /workspaces/:wsId/reports: the workspace's reports (versioned documents of
 * live run charts and tables). Writers create, delete and import runs;
 * viewers only open.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { FileBarChart, Plus, Upload } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { trackingReportsApi, type ReportSummary } from '@/api/trackingReports';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { ImportRunsDialog } from '@/components/tracking/ImportRunsDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';

export function Reports() {
  const { t } = useTranslation('reports');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [toDelete, setToDelete] = useState<ReportSummary | null>(null);
  const [title, setTitle] = useState('');
  const [project, setProject] = useState('');

  const list = useQuery({ queryKey: ['tracking-reports', wsId], queryFn: () => trackingReportsApi.listReports(wsId), enabled: !!wsId });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), enabled: creating && !!wsId });

  const create = useMutation({
    mutationFn: () => trackingReportsApi.createReport(wsId, { title: title.trim(), project_id: project || null }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: ['tracking-reports', wsId] });
      setCreating(false);
      setTitle('');
      navigate(`/workspaces/${wsId}/reports/${r.id}`);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => trackingReportsApi.deleteReport(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['tracking-reports', wsId] });
      setToDelete(null);
    },
  });

  const rows = list.data ?? [];
  const projectName = (id: string | null) => projects.data?.find((p) => p.id === id)?.name;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('list.title')}
        meta={<WithHelp id="workspace.trkReport">{t('list.subtitle')}</WithHelp>}
        actions={
          canWrite ? (
            <div className="flex flex-wrap items-center gap-2">
              <Link to={`/workspaces/${wsId}/runs/charts`} className="btn-secondary">
                {t('list.dashboards')}
              </Link>
              <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setImporting(true)}>
                <Upload className="h-4 w-4" aria-hidden />
                {t('import.open')}
              </button>
              <button type="button" className="btn-primary inline-flex items-center gap-1.5" onClick={() => setCreating(true)}>
                <Plus className="h-4 w-4" aria-hidden />
                {t('list.new')}
              </button>
            </div>
          ) : undefined
        }
      />

      {list.isLoading ? (
        <p className="text-sm text-ink-500">{t('states.loading')}</p>
      ) : list.isError ? (
        <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={FileBarChart}
          title={t('list.emptyTitle')}
          description={t('list.emptyBody')}
          action={canWrite ? { label: t('list.new'), onClick: () => setCreating(true), icon: Plus } : undefined}
        />
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('list.name')}</th>
                <th className="px-4 py-2 text-right font-medium">{t('list.versions')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('list.updated')}</th>
                {canWrite && (
                  <th className="px-4 py-2 text-right font-medium">
                    <span className="sr-only">{t('list.actions')}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                  <td className="px-4 py-2">
                    <Link to={`/workspaces/${wsId}/reports/${r.id}`} className="font-medium text-accent-700 hover:underline dark:text-accent-400">
                      {r.title}
                    </Link>
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">{r.current_version}</td>
                  <td className="px-4 py-2 text-ink-600 dark:text-ink-300">{formatDateTime(r.updated_at)}</td>
                  {canWrite && (
                    <td className="px-4 py-2 text-right">
                      <button type="button" className="btn-secondary" aria-label={t('list.deleteNamed', { name: r.title })} onClick={() => setToDelete(r)}>
                        {t('list.delete')}
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Dialog
        open={creating}
        onClose={() => setCreating(false)}
        size="sm"
        title={t('list.newTitle')}
        footer={
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setCreating(false)}>
              {t('actions.cancel')}
            </button>
            <button type="button" className="btn-primary" disabled={!title.trim() || create.isPending} onClick={() => create.mutate()}>
              {t('list.create')}
            </button>
          </div>
        }
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (title.trim() && !create.isPending) create.mutate();
          }}
        >
          <HelpLabel help="data.repTitle" label={t('list.titleField')} className="block text-sm">
            
            <input className="input mt-1 w-full" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </HelpLabel>
          <div>
            <HelpLabel htmlFor="rep-project" help="workspace.project">
              {t('list.projectField')}
            </HelpLabel>
            <Select
              id="rep-project"
              value={project}
              onChange={setProject}
              options={[{ value: '', label: t('list.noProject') }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]}
            />
            {project && <p className="mt-1 text-xs text-ink-500">{projectName(project)}</p>}
          </div>
          {create.isError && (
            <p role="alert" className="text-sm text-danger-600">
              {errorMessage(create.error)}
            </p>
          )}
        </form>
      </Dialog>

      <ConfirmDialog
        open={toDelete !== null}
        title={t('list.deleteTitle')}
        body={t('list.deleteBody', { name: toDelete?.title ?? '' })}
        confirmLabel={t('list.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />

      <ImportRunsDialog open={importing} onClose={() => setImporting(false)} wsId={wsId} />
    </div>
  );
}
