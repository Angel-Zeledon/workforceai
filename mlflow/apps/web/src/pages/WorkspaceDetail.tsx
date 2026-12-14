/**
 * /workspaces/:id — the workspace "Projects" page (the merged former
 * Dashboard + Projects). Project cards each carry their next step, computed
 * from real experiment/run stats; new or empty workspaces get the get-started
 * block. "New project" is the single primary action (modal).
 */
import { useEffect, useState } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowRight, Building2, Eye, FolderKanban, Plus, Settings, Sparkles } from 'lucide-react';
import { agencyApi, experimentsApi, projectsApi, workspacesApi } from '@/api/endpoints';
import type { AgencyClient, Experiment, Project } from '@/api/types';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { ResourceLoadError } from '@/components/ResourceLoadError';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { settingsPath } from '@/nav/settingsSections';
import { GetStartedChecklist } from '@/components/GetStartedChecklist';
import { StartHome } from '@/components/start/StartHome';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatRelativeTime } from '@/i18n/format';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type NextStepKind = 'data' | 'train' | 'running' | 'fix' | 'compare';

/** Where a project stands, from its experiments' run stats (undefined = not loaded). */
function nextStepFor(experiments: Experiment[] | undefined): NextStepKind | undefined {
  if (!experiments) return undefined;
  if (experiments.length === 0) return 'data';
  let total = 0;
  let succeeded = 0;
  let active = 0;
  for (const e of experiments) {
    total += e.run_stats.total;
    succeeded += e.run_stats.succeeded;
    active += e.run_stats.running + e.run_stats.queued;
  }
  if (active > 0) return 'running';
  if (succeeded > 0) return 'compare';
  if (total > 0) return 'fix';
  return 'train';
}

export function WorkspaceDetail() {
  const { t } = useTranslation('workspaces');
  // Routed as `/workspaces/:id` and (the old `/workspaces/:wsId/home` redirects here).
  const params = useParams<{ id: string; wsId: string }>();
  const id = params.id ?? params.wsId ?? '';

  const ws = useQuery({
    queryKey: ['workspaces', id],
    queryFn: () => workspacesApi.get(id),
    enabled: !!id,
  });
  // Agency mode: the client filter only exists once the workspace has clients.
  const agency = useQuery({
    queryKey: ['agency', id],
    queryFn: () => agencyApi.overview(id),
    enabled: !!id,
    retry: false,
  });
  const clients = agency.data?.enabled ? agency.data.clients : [];
  const [clientFilter, setClientFilter] = useState('');
  const activeFilter = clients.length > 0 ? clientFilter : '';
  const clientName = new Map(clients.map((c) => [c.id, c.name]));
  const projects = useQuery({
    queryKey: activeFilter ? ['projects', id, 'client', activeFilter] : ['projects', id],
    queryFn: () => (activeFilter ? projectsApi.list(id, activeFilter) : projectsApi.list(id)),
    enabled: !!id,
  });
  const { canWrite, isAdmin } = useWorkspaceAccess(id);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  // The shell's "New project" link lands here with `?new=project`: open the
  // dialog once, then drop the param so a reload or Back does not reopen it.
  const [search, setSearch] = useSearchParams();
  const wantsNew = search.get('new') === 'project';
  useEffect(() => {
    if (!wantsNew) return;
    if (canWrite) setNewProjectOpen(true);
    const next = new URLSearchParams(search);
    next.delete('new');
    setSearch(next, { replace: true });
  }, [wantsNew, canWrite, search, setSearch]);
  const [pageRaw, setPage] = useState(0);

  const projectCount = projects.data?.length ?? 0;
  const page = clampPage(pageRaw, projectCount);
  const visible = paginate(projects.data ?? [], page);

  // Experiments of the visible cards only (same key as ProjectDetail).
  const experiments = useQueries({
    queries: visible.map((p) => ({
      queryKey: ['experiments', p.id],
      queryFn: () => experimentsApi.list(p.id),
    })),
  });

  // A workspace that cannot be opened (403, 404, deleted): say so, with a way out.
  if (ws.error) {
    return (
      <ResourceLoadError
        title={t('detail.loadErrorTitle')}
        error={ws.error}
        backTo="/workspaces"
        backLabel={t('detail.backToWorkspaces')}
        onRetry={() => void ws.refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={ws.data?.name ?? t('states.loading', { ns: 'common' })}
        status={<HelpTip id="workspace.workspace" />}
        meta={ws.data?.description ? <span>{ws.data.description}</span> : undefined}
        primary={
          canWrite
            ? { label: t('detail.newProject'), icon: Plus, onClick: () => setNewProjectOpen(true) }
            : undefined
        }
        secondary={
          canWrite
            ? [{ label: t('detail.fromUseCase'), icon: Sparkles, to: `/workspaces/${id}/use-cases` }]
            : undefined
        }
        overflow={
          isAdmin
            ? [
                {
                  label: t('detail.renameOrDelete'),
                  icon: Settings,
                  to: settingsPath(id, 'general'),
                },
              ]
            : undefined
        }
      />

      {id && canWrite ? (
        <StartHome wsId={id} empty={!!projects.data && projectCount === 0 && activeFilter === ''} />
      ) : null}

      {id && canWrite ? <GetStartedChecklist wsId={id} /> : null}

      <section>
        <h2 className="sr-only">{t('detail.tabProjects')}</h2>

        {clients.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1"><label htmlFor="client-filter" className="text-[12.5px] font-medium text-ink-600 dark:text-ink-300">
              <span className="inline-flex items-center gap-1">
                {t('clients.filterLabel')}

              </span></label><HelpTip id="workspace.client" /></span>
            <select
              id="client-filter"
              className="input w-full max-w-[16rem] py-1"
              value={clientFilter}
              onChange={(e) => {
                setClientFilter(e.target.value);
                setPage(0);
              }}
            >
              <option value="">{t('clients.filterAll')}</option>
              <option value="none">{t('clients.filterNone')}</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        )}

        {projects.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {projects.error && (
          <div className="card text-sm text-danger-600">{errorMessage(projects.error)}</div>
        )}

        {projects.data && projectCount === 0 && activeFilter === '' && (
          <EmptyState
            icon={canWrite ? FolderKanban : Eye}
            title={canWrite ? t('detail.emptyTitle') : t('detail.readOnlyEmptyTitle')}
            description={canWrite ? t('detail.emptyBody') : t('detail.readOnlyEmptyBody')}
            action={
              canWrite
                ? { label: t('detail.emptyCta'), icon: Plus, onClick: () => setNewProjectOpen(true) }
                : undefined
            }
          />
        )}

        {projectCount > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 auto-rows-fr">
            {visible.map((p, i) => (
              <li key={p.id} className="h-full">
                <ProjectCard
                  project={p}
                  wsId={id}
                  next={nextStepFor(experiments[i]?.data)}
                  clientName={p.client_id ? clientName.get(p.client_id) : undefined}
                />
              </li>
            ))}
          </ul>
        )}
        <Pagination page={page} total={projectCount} onPage={setPage} className="mt-3" />
      </section>

      <NewProjectDialog
        workspaceId={id}
        clients={clients}
        open={newProjectOpen}
        onClose={() => setNewProjectOpen(false)}
      />
    </div>
  );
}

function ProjectCard({
  project: p,
  wsId,
  next,
  clientName,
}: {
  project: Project;
  wsId: string;
  next: NextStepKind | undefined;
  clientName?: string;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <Link
      to={`/workspaces/${wsId}/projects/${p.id}`}
      className="block h-full group rounded-xl bg-white dark:bg-ink-900 border border-ink-200 dark:border-ink-800 shadow-soft-1 p-4 hover:border-ink-300 dark:hover:border-ink-700 hover:shadow-soft-2 transition-all"
    >
      <div className="flex items-start gap-3 h-full">
        <span className="h-9 w-9 rounded-md bg-accent-50 dark:bg-accent-500/15 text-accent-600 dark:text-accent-400 flex items-center justify-center shrink-0">
          <FolderKanban className="h-[18px] w-[18px]" aria-hidden />
        </span>
        <div className="min-w-0 flex-1 flex flex-col">
          <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50 truncate group-hover:text-accent-700 dark:group-hover:text-accent-400 transition-colors">
            {p.name}
          </h3>
          {clientName ? (
            <p className="mt-0.5 flex items-center gap-1 text-[11px] text-ink-500 dark:text-ink-400">
              <Building2 className="h-3 w-3 shrink-0" aria-hidden />
              <span className="truncate">{clientName}</span>
            </p>
          ) : null}
          {p.description ? (
            <p className="mt-1 text-xs text-ink-500 line-clamp-2">{p.description}</p>
          ) : (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400 italic">
              {t('list.noDescription')}
            </p>
          )}
          <p
            className="mt-3 flex items-center gap-1.5 text-xs font-medium text-accent-700 dark:text-accent-400"
            data-testid="next-step"
          >
            <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden />
            <span className="truncate">
              {next ? t(`detail.next.${next}`) : t('states.loading', { ns: 'common' })}
            </span>
          </p>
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
  );
}

// ─── New-project dialog ──────────────────────────────────────────

function NewProjectDialog({
  workspaceId,
  clients,
  open,
  onClose,
}: {
  workspaceId: string;
  clients: AgencyClient[];
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [tagsInput, setTagsInput] = useState('');
  const [clientId, setClientId] = useState('');

  const create = useMutation({
    mutationFn: () =>
      projectsApi.create(workspaceId, {
        name: name.trim(),
        description: description || undefined,
        tags: tagsInput
          .split(',')
          .map((tag) => tag.trim())
          .filter(Boolean),
        ...(clientId ? { client_id: clientId } : {}),
      }),
    onSuccess: (project) => {
      qc.invalidateQueries({ queryKey: ['projects', workspaceId] });
      onClose();
      // The next step is inside the new project.
      navigate(`/workspaces/${workspaceId}/projects/${project.id}`);
    },
  });

  // Reset the form (and the previous error) on close.
  const { reset } = create;
  useEffect(() => {
    if (!open) {
      setName('');
      setDescription('');
      setTagsInput('');
      setClientId('');
      reset();
    }
  }, [open, reset]);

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
          if (name.trim() && !create.isPending) create.mutate();
        }}
        className="space-y-4"
      >
        <div>
          <label className="field" htmlFor="p-name">
            {t('fields.name', { ns: 'common' })} <span className="text-ink-500 dark:text-ink-400 font-normal" aria-hidden>*</span>
          </label>
          <input
            id="p-name"
            maxLength={128}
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
          <HelpLabel htmlFor="p-tags" help="workspace.projectTags">
            {t('fields.tags', { ns: 'common' })}
          </HelpLabel>
          <input
            id="p-tags"
            className="input"
            value={tagsInput}
            onChange={(e) => setTagsInput(e.target.value)}
            placeholder={t('newProject.tagsPlaceholder')}
          />
        </div>
        {clients.length > 0 && (
          <div>
            <HelpLabel htmlFor="p-client" help="workspace.client">
              {t('clients.field')}
            </HelpLabel>
            <select id="p-client" className="input" value={clientId} onChange={(e) => setClientId(e.target.value)}>
              <option value="">{t('clients.fieldNone')}</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <p className="mt-1 text-[12px] text-ink-500 dark:text-ink-400">{t('clients.fieldNote')}</p>
          </div>
        )}
        {create.error && <ErrorBanner error={create.error} />}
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

