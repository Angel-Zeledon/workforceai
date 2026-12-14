/**
 * /workspaces/:wsId/runs/charts ("Run charts", nav-personas; formerly /dashboards): saved dashboards of panels over a project's runs, and the threshold alerts on
 * run metrics (tab `?tab=alerts`). Writers create and delete; viewers open.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { LayoutDashboard, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { trackingBoardsApi, type DashboardSummary } from '@/api/trackingBoards';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { AlertsPanel } from '@/components/tracking/boards/AlertsPanel';
import { EmptyState } from '@/components/ui/EmptyState';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { useUrlTab } from '@/nav/useUrlTab';

type TabId = 'dashboards' | 'alerts';

export function Dashboards() {
  const { t } = useTranslation('boards');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const [toDelete, setToDelete] = useState<DashboardSummary | null>(null);
  const [name, setName] = useState('');
  const [project, setProject] = useState('');

  const tabs: TabItem<TabId>[] = [
    { value: 'dashboards', label: t('tabs.dashboards') },
    { value: 'alerts', label: t('tabs.alerts') },
  ];
  const tab = useUrlTab<TabId>({ tabs, defaultValue: 'dashboards', 'aria-label': t('tabs.aria') });

  const list = useQuery({ queryKey: ['tracking-dashboards', wsId], queryFn: () => trackingBoardsApi.listDashboards(wsId), enabled: !!wsId });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), enabled: !!wsId });
  const projectName = (id: string) => projects.data?.find((p) => p.id === id)?.name ?? '';

  const create = useMutation({
    mutationFn: () => trackingBoardsApi.createDashboard(wsId, { project_id: project, name: name.trim() }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['tracking-dashboards', wsId] });
      setCreating(false);
      setName('');
      navigate(`/workspaces/${wsId}/runs/charts/${d.id}`);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => trackingBoardsApi.deleteDashboard(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['tracking-dashboards', wsId] });
      setToDelete(null);
    },
  });
  const rows = list.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('list.title')}
        meta={<WithHelp id="workspace.trkDashboard">{t('list.subtitle')}</WithHelp>}
        tabs={<Tabs {...tab.tabsProps} />}
        actions={
          canWrite && tab.value === 'dashboards' ? (
            <button type="button" className="btn-primary inline-flex items-center gap-1.5" onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" aria-hidden />
              {t('list.new')}
            </button>
          ) : undefined
        }
      />
      <div {...tab.panelProps}>
        {tab.value === 'alerts' ? (
          <AlertsPanel wsId={wsId} canWrite={canWrite} />
        ) : list.isLoading ? (
          <p className="text-sm text-ink-500">{t('states.loading')}</p>
        ) : list.isError ? (
          <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={LayoutDashboard}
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
                  <th className="px-4 py-2 text-left font-medium">{t('list.project')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('list.panels')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('list.updated')}</th>
                  {canWrite && <th className="px-4 py-2" />}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                    <td className="px-4 py-2">
                      <Link to={`/workspaces/${wsId}/runs/charts/${r.id}`} className="font-medium text-accent-700 hover:underline dark:text-accent-400">
                        {r.name}
                      </Link>
                    </td>
                    <td className="px-4 py-2">{projectName(r.project_id)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{r.panel_count}</td>
                    <td className="px-4 py-2 text-ink-600 dark:text-ink-300">{r.updated_at ? formatDateTime(r.updated_at) : ''}</td>
                    {canWrite && (
                      <td className="px-4 py-2 text-right">
                        <button type="button" className="btn-secondary" aria-label={t('list.deleteNamed', { name: r.name })} onClick={() => setToDelete(r)}>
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
      </div>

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
            <button type="button" className="btn-primary" disabled={!name.trim() || !project || create.isPending} onClick={() => create.mutate()}>
              {t('list.create')}
            </button>
          </div>
        }
      >
        <div className="space-y-3">
          <label className="block text-sm">
            {t('list.nameField')}
            <input className="input mt-1 w-full" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </label>
          <div>
            <label htmlFor="dash-project" className="mb-1 block text-sm">
              {t('list.projectField')}
            </label>
            <Select
              id="dash-project"
              value={project}
              onChange={setProject}
              options={[{ value: '', label: t('list.pickProject') }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]}
            />
          </div>
          {create.isError && (
            <p role="alert" className="text-sm text-danger-600">
              {errorMessage(create.error)}
            </p>
          )}
        </div>
      </Dialog>
      <ConfirmDialog
        open={toDelete !== null}
        title={t('list.deleteTitle')}
        body={t('list.deleteBody', { name: toDelete?.name ?? '' })}
        confirmLabel={t('list.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </div>
  );
}
