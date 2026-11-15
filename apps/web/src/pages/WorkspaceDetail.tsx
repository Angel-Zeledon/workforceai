/**
 * /workspaces/:id — workspace landing page.
 *
 * Hero (name + description + primary CTA) → stats strip → Projects
 * section → Data sources section. Create flows are **modals**, not
 * always-visible side panels — the page stays readable when you're
 * scanning, and the empty state has a clear single CTA.
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  dataSourcesApi,
  deploymentsApi,
  pipelinesApi,
  projectsApi,
  workspacesApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime, formatRelativeTime } from '@/i18n/format';

export function WorkspaceDetail() {
  const { t } = useTranslation('workspaces');
  const { id = '' } = useParams<{ id: string }>();

  const ws = useQuery({
    queryKey: ['workspaces', id],
    queryFn: () => workspacesApi.get(id),
    enabled: !!id,
  });
  const projects = useQuery({
    queryKey: ['projects', id],
    queryFn: () => projectsApi.list(id),
    enabled: !!id,
  });
  const dataSources = useQuery({
    queryKey: ['data-sources', id],
    queryFn: () => dataSourcesApi.list(id),
    enabled: !!id,
  });
  const pipelines = useQuery({
    queryKey: ['pipelines', 'by-workspace', id],
    queryFn: () => pipelinesApi.list(id),
    enabled: !!id,
  });
  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', id],
    queryFn: () => deploymentsApi.list(id),
    enabled: !!id,
  });

  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [tab, setTab] = useState<'projects' | 'data'>('projects');
  const [pageRaw, setPage] = useState(0);

  const projectCount = projects.data?.length ?? 0;
  const page = clampPage(pageRaw, projects.data?.length ?? 0);
  const dataSourceCount = dataSources.data?.length ?? 0;
  const pipelineCount = pipelines.data?.length ?? 0;
  const deploymentCount = deployments.data?.length ?? 0;

  return (
    <div className="space-y-6">
      {/* ─── Hero ─────────────────────────────────────────────── */}
      <PageHeader
        title={ws.data?.name ?? t('states.loading', { ns: 'common' })}
        subtitle={ws.data?.description || undefined}
        actions={
          <button
            type="button"
            onClick={() => setNewProjectOpen(true)}
            className="btn-primary shrink-0"
          >
            <PlusIcon />
            {t('detail.newProject')}
          </button>
        }
        breadcrumb={
          <nav className="text-xs text-ink-500">
              <Link to="/" className="hover:text-ink-900 dark:text-ink-50 transition-colors">
                {t('detail.breadcrumb')}
              </Link>
              <span className="mx-1.5 text-ink-300">/</span>
              <span className="text-ink-700 dark:text-ink-300">{ws.data?.name ?? '…'}</span>
            </nav>
        }
      />

      {/* ─── Stats strip ─────────────────────────────────────── */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-px rounded-xl overflow-hidden bg-ink-200 dark:bg-ink-800 border border-ink-200 dark:border-ink-800">
        <Stat label={t('detail.statProjects')} value={projectCount} />
        <Stat label={t('detail.statDataSources')} value={dataSourceCount} />
        <Stat
          label={t('detail.statModelVersions')}
          value={pipelineCount}
          to={`/workspaces/${id}/models`}
        />
        <Stat
          label={t('detail.statDeployments')}
          value={deploymentCount}
          to={`/workspaces/${id}/deployments`}
        />
      </div>

      <Tabs
        aria-label={t('detail.tabsAria')}
        value={tab}
        onChange={setTab}
        tabs={[
          { value: 'projects', label: t('detail.tabProjects'), badge: projectCount },
          { value: 'data', label: t('detail.tabDataSources'), badge: dataSourceCount },
        ]}
      >
        {tab === 'data' ? (
          id ? <DataSourcesSection workspaceId={id} /> : null
        ) : (
          <section>
            <h2 className="sr-only">{t('detail.tabProjects')}</h2>

            {projects.isLoading && (
              <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
            )}
            {projects.error && (
              <div className="card text-sm text-danger-600">
                {errorMessage(projects.error)}
              </div>
            )}

            {projects.data && projectCount === 0 && (
              <EmptyState
                icon={<FolderIcon />}
                title={t('detail.emptyTitle')}
                description={t('detail.emptyBody')}
                cta={{
                  label: t('detail.emptyCta'),
                  onClick: () => setNewProjectOpen(true),
                }}
              />
            )}

            {projectCount > 0 && (
              <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 auto-rows-fr">
                {paginate(projects.data ?? [], page).map((p) => (
                  <li key={p.id} className="h-full">
                    <Link
                      to={`/workspaces/${id}/projects/${p.id}`}
                      className="block h-full group rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 p-4 hover:border-ink-300 dark:hover:border-ink-700 hover:shadow-soft-2 transition-all"
                    >
                      <div className="flex items-start gap-3 h-full">
                        <span className="h-9 w-9 rounded-md bg-accent-50 dark:bg-accent-500/15 text-accent-600 dark:text-accent-400 flex items-center justify-center shrink-0">
                          <FolderIcon />
                        </span>
                        <div className="min-w-0 flex-1 flex flex-col">
                          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 truncate group-hover:text-accent-700 dark:group-hover:text-accent-400 transition-colors">
                            {p.name}
                          </h3>
                          {p.description ? (
                            <p className="mt-1 text-xs text-ink-500 line-clamp-2">
                              {p.description}
                            </p>
                          ) : (
                            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400 italic">
                              {t('list.noDescription')}
                            </p>
                          )}
                          <div className="mt-auto pt-3 flex items-center justify-between gap-3 text-[11px] text-ink-500">
                            <span title={formatDateTime(p.created_at)}>
                              {t('detail.createdAgo', { when: formatRelativeTime(p.created_at) })}
                            </span>
                            {p.tags.length > 0 && (
                              <span className="flex flex-wrap gap-1 justify-end">
                                {p.tags.slice(0, 3).map((tag) => (
                                  <span key={tag} className="pill-neutral">
                                    {tag}
                                  </span>
                                ))}
                                {p.tags.length > 3 && (
                                  <span className="text-ink-500 dark:text-ink-400">+{p.tags.length - 3}</span>
                                )}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            <Pagination page={page} total={projectCount} onPage={setPage} className="mt-3" />
          </section>
        )}
      </Tabs>

      {/* ─── New-project modal ─────────────────────────────── */}
      <NewProjectDialog
        workspaceId={id}
        open={newProjectOpen}
        onClose={() => setNewProjectOpen(false)}
      />
    </div>
  );
}

// ─── Stats card ────────────────────────────────────────────────────

function Stat({
  label,
  value,
  hint,
  to,
}: {
  label: string;
  value: number | string;
  hint?: string;
  to?: string;
}) {
  const inner = (
    <>
      <div className="text-xs font-medium text-ink-500 uppercase tracking-wider">
        {label}
      </div>
      <div className="mt-1 text-2xl font-semibold text-ink-900 dark:text-ink-50 tabular-nums">
        {value}
      </div>
      {hint && <div className="text-xs text-ink-500 dark:text-ink-400 mt-0.5">{hint}</div>}
    </>
  );
  if (to) {
    return (
      <Link
        to={to}
        className="bg-white dark:bg-ink-900 px-4 py-4 hover:bg-ink-50 dark:hover:bg-ink-800/40 transition-colors"
      >
        {inner}
      </Link>
    );
  }
  return (
    <div className="bg-white dark:bg-ink-900 px-4 py-4">
      {inner}
    </div>
  );
}

// ─── Empty state primitive ────────────────────────────────────────

function EmptyState({
  icon,
  title,
  description,
  cta,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  cta: { label: string; onClick: () => void };
}) {
  return (
    <div className="rounded-xl bg-white dark:bg-ink-900 border border-dashed border-ink-300 dark:border-ink-700 px-6 py-12 text-center">
      <div className="mx-auto h-12 w-12 rounded-xl bg-accent-50 text-accent-600 flex items-center justify-center mb-4">
        {icon}
      </div>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
      <p className="mt-1.5 text-sm text-ink-500 max-w-md mx-auto">
        {description}
      </p>
      <button
        type="button"
        onClick={cta.onClick}
        className="btn-primary mt-6"
      >
        <PlusIcon />
        {cta.label}
      </button>
    </div>
  );
}

// ─── New-project dialog ──────────────────────────────────────────

function NewProjectDialog({
  workspaceId,
  open,
  onClose,
}: {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [tagsInput, setTagsInput] = useState('');

  // Reset state on close.
  useEffect(() => {
    if (!open) {
      setName('');
      setDescription('');
      setTagsInput('');
    }
  }, [open]);

  const create = useMutation({
    mutationFn: () =>
      projectsApi.create(workspaceId, {
        name,
        description: description || undefined,
        tags: tagsInput
          .split(',')
          .map((tag) => tag.trim())
          .filter(Boolean),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['projects', workspaceId] });
      onClose();
    },
  });

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('newProject.title')}
      description={t('newProject.description')}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) create.mutate();
        }}
        className="space-y-4"
      >
        <div>
          <label className="field" htmlFor="p-name">
            {t('fields.name', { ns: 'common' })} <span className="text-ink-500 dark:text-ink-400 font-normal" aria-hidden>*</span>
          </label>
          <input
            id="p-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('newProject.namePlaceholder')}
            autoFocus
            required
          />
        </div>
        <div>
          <label className="field" htmlFor="p-desc">
            {t('fields.description', { ns: 'common' })}
          </label>
          <textarea
            id="p-desc"
            className="input resize-none"
            rows={3}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t('newProject.descriptionPlaceholder')}
          />
        </div>
        <div>
          <label className="field" htmlFor="p-tags">
            {t('fields.tags', { ns: 'common' })}
          </label>
          <input
            id="p-tags"
            className="input"
            value={tagsInput}
            onChange={(e) => setTagsInput(e.target.value)}
            placeholder={t('newProject.tagsPlaceholder')}
          />
        </div>
        {create.error && <p className="error">{errorMessage(create.error)}</p>}
        <div className="flex items-center justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className="btn-ghost">
            {t('actions.cancel', { ns: 'common' })}
          </button>
          <button
            type="submit"
            className="btn-primary"
            disabled={create.isPending || !name.trim()}
          >
            {create.isPending ? t('newProject.submitting') : t('newProject.submit')}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

// ─── Icons ────────────────────────────────────────────────────────

const sx = {
  width: '14',
  height: '14',
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: '2',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

function PlusIcon() {
  return (
    <svg {...sx}>
      <path d="M12 5v14 M5 12h14" />
    </svg>
  );
}
function FolderIcon() {
  return (
    <svg {...{ ...sx, width: '18', height: '18' }}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    </svg>
  );
}
