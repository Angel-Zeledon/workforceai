/**
 * /workspaces/:wsId/models — the Models section (spec N9).
 *
 * One page, three URL tabs: Registry (this list), Approvals and Lineage
 * (the former sibling pages, now panels). At project level (`?project=`)
 * the registry is filtered to that project; "Show all projects" drops the
 * filter. Tab ids: `registry` (default, no param), `approvals`, `lineage`.
 *
 * The LLM gateway, prompts, traces and fine-tuning (formerly tabs here) are
 * pages of the AI group now (nav-personas); their old `?tab=` URLs redirect.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useParams, useSearchParams } from 'react-router-dom';
import { Boxes, Package, Plus, Upload } from 'lucide-react';
import { MOVED_MODEL_TABS } from '@/nav/settingsSections';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { Dialog } from '@/components/Dialog';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { Tabs } from '@/components/ui/Tabs';
import { clampPage, paginate } from '@/components/ui/paginate';
import { errorMessage } from '@/api/client';
import { governanceApi, registryApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { EMPTY_VALUE, formatDate } from '@/i18n/format';
import { useNavContext } from '@/nav/useNavContext';
import { useUrlTab } from '@/nav/useUrlTab';
import { ApprovalsPanel } from '@/pages/Approvals';
import { ValidationInbox } from '@/components/deploy/ValidationPanel';
import { LineagePanel } from '@/pages/Lineage';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { ImportModelDialog } from '@/components/models/ImportModelDialog';
import { PageTour } from '@/components/onboarding/PageTour';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

export type ModelsTab = 'registry' | 'approvals' | 'lineage';

/** Old AI tabs (`?tab=llms|prompts|traces|finetune|agents`) live on their own pages now. */
export function RegisteredModels() {
  const [params] = useSearchParams();
  const { wsId = '' } = useParams<{ wsId: string }>();
  const moved = MOVED_MODEL_TABS[params.get('tab') ?? ''];
  if (moved) {
    const rest = new URLSearchParams(params);
    rest.delete('tab');
    const qs = rest.toString();
    return <Navigate replace to={`/workspaces/${wsId}${moved}${qs ? `?${qs}` : ''}`} />;
  }
  return <ModelRegistry />;
}

function ModelRegistry() {
  const { t } = useTranslation('models');
  const { t: tt } = useTranslation('training');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const nav = useNavContext();
  const [, setParams] = useSearchParams();
  const projectId = nav.projectId ?? null;
  const [newOpen, setNewOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const { canWrite } = useWorkspaceAccess(wsId);
  const [rawPage, setPage] = useState(0);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  // Same key as the Approvals panel's default ("pending") filter: one fetch.
  const pending = useQuery({
    queryKey: ['approvals', wsId, 'pending'],
    queryFn: () => governanceApi.list(wsId, 'pending'),
    enabled: !!wsId,
  });
  const pendingCount = pending.data?.length ?? 0;

  const tab = useUrlTab<ModelsTab>({
    tabs: [
      { value: 'registry', label: t('tabs.registry') },
      { value: 'approvals', label: t('tabs.approvals'), badge: pendingCount > 0 ? pendingCount : undefined },
      { value: 'lineage', label: t('tabs.lineage') },
    ],
    'aria-label': t('tabs.label'),
  });

  const list = useQuery({
    queryKey: ['registered-models', wsId],
    queryFn: () => registryApi.list(wsId),
    enabled: !!wsId,
  });
  const models = (list.data ?? []).filter((m) => !projectId || m.project_id === projectId);
  const page = clampPage(rawPage, models.length);

  const create = useMutation({
    mutationFn: () =>
      registryApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || undefined,
        project_id: projectId ?? undefined,
      }),
    onSuccess: () => {
      setNewOpen(false);
      setName('');
      setDescription('');
      qc.invalidateQueries({ queryKey: ['registered-models', wsId] });
    },
  });

  const showAll = () =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete('project');
        return next;
      },
      { replace: true },
    );
  const detailSuffix = projectId ? `?project=${encodeURIComponent(projectId)}` : '';

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('registeredModels.title')}
        meta={
          <>
            {t('registeredModels.subtitle')} <HelpTip id="runs.registry" />
          </>
        }
        primary={
          canWrite && tab.value === 'registry'
            ? { label: t('registeredModels.newModel'), icon: Plus, onClick: () => setNewOpen(true) }
            : undefined
        }
        secondary={[
          ...(canWrite && tab.value === 'registry'
            ? [{ label: t('importModel.button'), icon: Upload, onClick: () => setImportOpen(true) }]
            : []),
          { label: tt('pkg.title'), icon: Package, to: `/workspaces/${wsId}/model-packages` },
        ]}
        tabs={<Tabs {...tab.tabsProps} />}
      />
      <PageTour id="models" />

      <div {...tab.panelProps} className="space-y-5">
        {tab.value === 'approvals' && <ApprovalsPanel />}
        {tab.value === 'approvals' && <ValidationInbox workspaceId={wsId} />}
        {tab.value === 'lineage' && <LineagePanel />}
        {tab.value === 'registry' && (
          <>
            {projectId && (
              <div className="flex flex-wrap items-center gap-3 text-sm text-ink-600 dark:text-ink-300">
                <span>
                  {t('registeredModels.filteredBy', {
                    project: nav.entities.project?.name ?? t('registeredModels.thisProject'),
                  })}
                </span>
                <button type="button" className="btn-secondary text-xs" onClick={showAll}>
                  {t('registeredModels.showAll')}
                </button>
              </div>
            )}

            {list.isLoading && (
              <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
            )}
            {list.isError && (
              <div className="card space-y-3" role="alert">
                <p className="text-sm text-danger-700 dark:text-danger-400">
                  {errorMessage(list.error)}
                </p>
                <Button onClick={() => void list.refetch()}>
                  {t('actions.retry', { ns: 'common' })}
                </Button>
              </div>
            )}
            {list.data && models.length === 0 && (
              <EmptyState
                icon={Boxes}
                title={t('registeredModels.emptyTitle')}
                description={t('registeredModels.emptyBody')}
                nextStep={{ label: t('registeredModels.emptyNextStep'), to: `/workspaces/${wsId}` }}
                extra={<EmptyNext wsId={wsId} />}
                action={
                  canWrite
                    ? { label: t('registeredModels.newModel'), onClick: () => setNewOpen(true) }
                    : undefined
                }
              />
            )}
            {models.length > 0 && (
              <div className="card overflow-hidden p-0">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                      <tr>
                        <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                        <th className="px-4 py-2 text-left font-medium">
                          {t('fields.description', { ns: 'common' })}
                        </th>
                        <th className="px-4 py-2 text-left font-medium">
                          <WithHelp id="runs.currentVersion">{t('registeredModels.currentVersion')}</WithHelp>
                        </th>
                        <th className="px-4 py-2 text-left font-medium">{t('fields.created', { ns: 'common' })}</th>
                        <th className="px-4 py-2 text-right" />
                      </tr>
                    </thead>
                    <tbody>
                      {paginate(models, page).map((m) => (
                        <tr
                          key={m.id}
                          className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                        >
                          <td className="px-4 py-2 font-medium">
                            <Link to={`/workspaces/${wsId}/models/${m.id}${detailSuffix}`} className="hover:underline">
                              {m.name}
                            </Link>
                          </td>
                          <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                            {m.description ?? <span className="text-ink-500 dark:text-ink-400">—</span>}
                          </td>
                          <td className="px-4 py-2">
                            {m.current_version != null ? (
                              <span className="tabular-nums">
                                {t('registeredModels.versionShort', { version: m.current_version })}
                              </span>
                            ) : (
                              <span className="text-ink-500 dark:text-ink-400">—</span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-xs text-ink-500">
                            {m.created_at ? formatDate(m.created_at, 'date') : EMPTY_VALUE}
                          </td>
                          <td className="px-4 py-2 text-right">
                            <Link
                              to={`/workspaces/${wsId}/models/${m.id}${detailSuffix}`}
                              className="text-accent-700 hover:text-accent-800 dark:text-accent-300"
                            >
                              {t('registeredModels.open')}
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination
                  page={page}
                  total={models.length}
                  onPage={setPage}
                  className="border-t border-ink-200 dark:border-ink-800 px-4 py-2"
                />
              </div>
            )}
          </>
        )}
      </div>

      <ImportModelDialog wsId={wsId} projectId={projectId} open={importOpen} onClose={() => setImportOpen(false)} />

      <Dialog
        open={newOpen}
        onClose={() => {
          setNewOpen(false);
          create.reset();
        }}
        title={t('registeredModels.newDialogTitle')}
        size="sm"
      >
        <div className="space-y-3">
          <HelpLabel help="runs.rmName" label={<span className="muted small">{t('fields.name', { ns: 'common' })}</span>} className="field">
            
            <input
              className="input w-full"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t('registeredModels.namePlaceholder')}
              autoFocus
            />
          </HelpLabel>
          <HelpLabel help="runs.rmDescription" label={<span className="muted small">{t('registeredModels.descriptionLabel')}</span>} className="field">
            
            <textarea
              className="input w-full"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </HelpLabel>
          {create.error ? (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(create.error)}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-secondary" onClick={() => setNewOpen(false)}>
              {t('actions.cancel', { ns: 'common' })}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={!name.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? t('registeredModels.submitting') : t('registeredModels.submit')}
            </button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
