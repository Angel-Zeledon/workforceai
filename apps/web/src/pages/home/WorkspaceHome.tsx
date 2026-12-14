/**
 * /workspaces/:wsId: the role home (nav-personas, U§2).
 *
 * The person's persona preset picks the role section (several presets: a
 * "View as" switch, `?as=`); the first time it asks "What do you mostly do?".
 * Every role shares "Continue where you left off", "Needs your attention",
 * the project strip and, once inbox-activity lands, the inbox panel.
 *
 * The Projects list moved to /workspaces/:wsId/projects; the shell's old
 * "New project" link (`?new=project`) is forwarded there.
 */
import { lazy, Suspense, type ComponentType } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, Navigate, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { FolderKanban, Plus, Settings2 } from 'lucide-react';
import { projectsApi, workspacesApi } from '@/api/endpoints';
import { PersonaPicker } from '@/components/personas/PersonaPicker';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { isPersona, PERSONA_PRESETS, type Persona } from '@/nav/personas';
import { usePersonas } from '@/state/uiState';
import { AeHome } from '@/pages/home/AeHome';
import { DaHome } from '@/pages/home/DaHome';
import { DeHome } from '@/pages/home/DeHome';
import { DsHome } from '@/pages/home/DsHome';
import { MleHome } from '@/pages/home/MleHome';
import { AttentionCard, ContinueCard, HOME_QUERY, HomeList, HomeSection } from '@/pages/home/HomeWidgets';

export const ROLE_HOMES: Record<Persona, ComponentType<{ wsId: string }>> = {
  de: DeHome,
  ds: DsHome,
  da: DaHome,
  mle: MleHome,
  ae: AeHome,
};

/**
 * Seam for inbox-activity: when `components/inbox/InboxPanel.tsx` exists it
 * is shown on Home (no import error while it does not).
 */
const inboxModules = import.meta.glob<{ InboxPanel?: ComponentType<{ wsId: string }> }>('../../components/inbox/InboxPanel.tsx');
const inboxLoader = Object.values(inboxModules)[0];
const InboxPanel = inboxLoader
  ? lazy(async () => {
      const m = await inboxLoader();
      return { default: m.InboxPanel ?? (() => null) };
    })
  : null;

export function WorkspaceHome() {
  const params = useParams<{ id?: string; wsId?: string }>();
  const wsId = params.wsId ?? params.id ?? '';
  const { t } = useTranslation('home');
  const { t: tn } = useTranslation('nav');
  const [search, setSearch] = useSearchParams();
  const loc = useLocation();
  const { personas, answered, loaded } = usePersonas();

  const ws = useQuery({ queryKey: ['workspaces', wsId], queryFn: () => workspacesApi.get(wsId), enabled: !!wsId, ...HOME_QUERY });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), enabled: !!wsId, ...HOME_QUERY });

  // Old "New project" links pointed at the workspace root.
  if (search.get('new') === 'project') {
    return <Navigate replace to={{ pathname: `/workspaces/${wsId}/projects`, search: loc.search, hash: loc.hash }} />;
  }

  const asParam = search.get('as');
  const current: Persona | undefined =
    isPersona(asParam) && personas.includes(asParam) ? asParam : personas[0];
  const Role = current ? ROLE_HOMES[current] : undefined;
  const setAs = (p: Persona) =>
    setSearch(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (p === personas[0]) next.delete('as');
        else next.set('as', p);
        return next;
      },
      { replace: true },
    );

  return (
    <div className="space-y-5">
      <PageHeader
        title={
          <span className="inline-flex items-center gap-1">
            {current ? t('personaHome', { persona: tn(`personas.names.${current}`) }) : t('title')}
            <HelpTip id="workspace.home" />
          </span>
        }
        meta={ws.data?.name ? <span>{t('subtitle', { workspace: ws.data.name })}</span> : undefined}
        secondary={answered ? [{ label: tn('personas.change'), icon: Settings2, to: '/account#persona' }] : undefined}
      />

      {loaded && !answered && <PersonaPicker variant="card" />}

      {personas.length > 1 && (
        <div role="group" aria-label={t('viewAs')} className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-medium text-ink-500 dark:text-ink-400">{t('viewAs')}</span>
          {personas.map((p) => {
            const Icon = PERSONA_PRESETS[p].icon;
            const on = p === current;
            return (
              <button
                key={p}
                type="button"
                aria-pressed={on}
                onClick={() => setAs(p)}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                  on
                    ? 'border-accent-400 bg-accent-50 text-accent-700 dark:border-accent-500/50 dark:bg-accent-500/15 dark:text-accent-300'
                    : 'border-ink-200 text-ink-600 hover:bg-ink-50 dark:border-ink-800 dark:text-ink-300 dark:hover:bg-ink-800'
                }`}
              >
                <Icon size={13} aria-hidden />
                {tn(`personas.names.${p}`)}
              </button>
            );
          })}
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {Role && wsId ? <Role wsId={wsId} /> : null}
          <HomeSection
            title={t('projects.title')}
            action={
              <Link to={`/workspaces/${wsId}/projects`} className="text-xs font-medium text-accent-700 hover:underline dark:text-accent-400">
                {t('projects.all')}
              </Link>
            }
          >
            <HomeList
              empty={t('projects.empty')}
              rows={(projects.data ?? []).slice(0, 6).map((p) => ({
                key: p.id,
                label: p.name,
                to: `/workspaces/${wsId}/projects/${p.id}`,
                icon: FolderKanban,
              }))}
            />
            <Link
              to={`/workspaces/${wsId}/projects?new=project`}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-accent-700 hover:underline dark:text-accent-400"
            >
              <Plus size={14} aria-hidden />
              {t('projects.new')}
            </Link>
          </HomeSection>
        </div>
        <div className="space-y-5">
          {InboxPanel && wsId ? (
            <Suspense fallback={null}>
              <InboxPanel wsId={wsId} />
            </Suspense>
          ) : null}
          {wsId && <AttentionCard wsId={wsId} />}
          {wsId && <ContinueCard wsId={wsId} />}
        </div>
      </div>
    </div>
  );
}
