/**
 * /workspaces/:wsId/dashboards: the workspace's dashboards (versioned documents of panels over approved
 * metrics and saved questions). Writers create and delete; viewers only open.
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { LayoutDashboard, LayoutTemplate, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsApi } from '@/api/endpoints';
import type { DashboardSummary } from '@/api/dashboardTypes';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { emptySpec } from '@/components/dashboards/dashboards.helpers';
import { Dialog } from '@/components/Dialog';
import { TemplateDialog } from '@/components/dashboards/TemplateDialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime } from '@/i18n/format';
import { PageTour } from '@/components/onboarding/PageTour';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export function Dashboards() {
  const { t } = useTranslation('dashboards');
  const { t: tc } = useTranslation('common');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { t: td } = useTranslation('dashboardsDepth');
  const [creating, setCreating] = useState(false);
  const [fromTemplate, setFromTemplate] = useState(false);
  const [name, setName] = useState('');
  const [toDelete, setToDelete] = useState<DashboardSummary | null>(null);

  const list = useQuery({ queryKey: ['dashboards', wsId], queryFn: () => dashboardsApi.list(wsId), enabled: !!wsId });

  const create = useMutation({
    mutationFn: () => dashboardsApi.create(wsId, emptySpec(name.trim())),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['dashboards', wsId] });
      setCreating(false);
      setName('');
      navigate(`/workspaces/${wsId}/dashboards/${d.id}?edit=1`);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => dashboardsApi.remove(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['dashboards', wsId] });
      setToDelete(null);
    },
  });

  const items = list.data?.items ?? [];
  const writable = canWrite && (list.data?.can_write ?? true);
  const max = list.data?.max_dashboards ?? null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('title')}
        meta={
          <span className="inline-flex flex-wrap items-center gap-x-3">
            <WithHelp id="data.dashboardBuilder">{t('meta')}</WithHelp>
            {max !== null ? <WithHelp id="data.dashboardUsage">
                <span className="text-ink-500">{t('limit', { used: items.length, max })}</span>
              </WithHelp> : null}
          </span>
        }
        actions={
          writable ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1">
                <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setFromTemplate(true)}>
                  <LayoutTemplate className="h-4 w-4" aria-hidden />
                  {td('templates.open')}
                </button>
                <HelpTip id="bidash.templates" />
              </span>
              <button type="button" className="btn-primary inline-flex items-center gap-1.5" onClick={() => setCreating(true)}>
                <Plus className="h-4 w-4" aria-hidden />
                {t('new')}
              </button>
            </div>
          ) : undefined
        }
      />
      <PageTour id="dashboards" />

      {list.isLoading ? (
        <p className="text-sm text-ink-500">{tc('states.loading')}</p>
      ) : list.isError ? (
        <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={LayoutDashboard}
          title={t('emptyTitle')}
          description={t('emptyBody')}
          extra={<EmptyNext wsId={wsId} />}
          action={writable ? { label: t('new'), onClick: () => setCreating(true), icon: Plus } : undefined}
        />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((d) => (
            <li key={d.id} className="card flex flex-col gap-2">
              <Link to={`/workspaces/${wsId}/dashboards/${d.id}`} className="font-medium text-accent-700 hover:underline dark:text-accent-400">
                {d.name}
              </Link>
              <p className="text-sm text-ink-500">
                <WithHelp id="data.dashboardPanels">{t('panelsCount', { count: d.panel_count })}</WithHelp>
              </p>
              <p className="text-xs text-ink-500">{t('updated', { date: formatDateTime(d.updated_at) })}</p>
              {writable ? (
                <div className="mt-auto flex justify-end">
                  <button type="button" className="btn-secondary" aria-label={`${t('delete')}: ${d.name}`} onClick={() => setToDelete(d)}>
                    {t('delete')}
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={creating}
        onClose={() => setCreating(false)}
        size="sm"
        title={t('newTitle')}
        footer={
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setCreating(false)}>
              {tc('actions.cancel')}
            </button>
            <button type="button" className="btn-primary" disabled={!name.trim() || create.isPending} onClick={() => create.mutate()}>
              {t('create')}
            </button>
          </div>
        }
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && !create.isPending) create.mutate();
          }}
        >
          <div>
            <HelpLabel htmlFor="dash-name" help="data.dashboardName">
              {t('nameLabel')}
            </HelpLabel>
            <input id="dash-name" className="input w-full" value={name} maxLength={120} placeholder={t('namePlaceholder')} onChange={(e) => setName(e.target.value)} />
          </div>
          {create.isError ? (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(create.error)}
            </p>
          ) : null}
        </form>
      </Dialog>

      <TemplateDialog
        open={fromTemplate}
        workspaceId={wsId}
        canWrite={writable}
        onClose={() => setFromTemplate(false)}
        onCreated={(d) => {
          setFromTemplate(false);
          navigate(`/workspaces/${wsId}/dashboards/${d.id}`);
        }}
      />

      <ConfirmDialog
        open={toDelete !== null}
        title={t('deleteTitle')}
        body={t('deleteBody', { name: toDelete?.name ?? '' })}
        confirmLabel={t('delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </div>
  );
}
