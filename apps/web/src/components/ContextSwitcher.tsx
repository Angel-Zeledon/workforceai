/**
 * Context switcher (spec 2.3): the card under the brand that names where the
 * user is (workspace small, project bold) and opens a popover to change it:
 * projects of this workspace (check on the current one), "All projects",
 * "New project", then the workspaces.
 *
 * Three looks share one popover: the expanded sidebar card, the collapsed
 * rail (avatar only) and the compact mobile chip in the top bar.
 */
import { useEffect, useId, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Check, ChevronDown, ChevronsUpDown, FolderKanban, House, LayoutGrid, Plus } from 'lucide-react';
import { projectsApi, workspacesApi } from '@/api/endpoints';
import { useAuthStore } from '@/state/auth';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { workspaceLandingPath } from '@/nav/lastProject';
import { OPEN_PROJECT_PICKER_EVENT } from '@/nav/stableNav';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/** Avatar colours, picked by a stable hash of the id (never by position). */
const AVATAR_COLORS = ['#0891b2', '#7c3aed', '#2563eb', '#059669', '#d97706', '#db2777'] as const;

function avatarColor(id: string | undefined): string {
  if (!id) return '#71717a';
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length]!;
}

function Avatar({ id, name, size = 26 }: { id?: string; name?: string; size?: number }) {
  return (
    <span
      aria-hidden
      className="flex shrink-0 items-center justify-center font-semibold text-white"
      style={{
        width: size,
        height: size,
        borderRadius: size >= 24 ? 7 : 5,
        fontSize: size >= 24 ? 12 : 10,
        background: avatarColor(id),
      }}
    >
      {(name ?? '').trim().slice(0, 1).toUpperCase() || (
        <House size={Math.round(size * 0.55)} strokeWidth={2} />
      )}
    </span>
  );
}

export interface ContextSwitcherProps {
  wsId?: string;
  projectId?: string;
  workspaceName?: string;
  projectName?: string;
  /** `card`: expanded sidebar; `rail`: collapsed sidebar; `chip`: mobile top bar. */
  variant: 'card' | 'rail' | 'chip';
}

export function ContextSwitcher({ wsId, projectId, workspaceName, projectName, variant }: ContextSwitcherProps) {
  const { t } = useTranslation('nav');
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const userId = useAuthStore((s) => s.user?.id ?? null);

  // Close on outside click and Escape (Escape gives focus back to the trigger).
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const timer = setTimeout(() => document.addEventListener('click', onDoc), 0);
    document.addEventListener('keydown', onKey);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('click', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // A sidebar item that needs a project opens this menu (see `stableNav`).
  useEffect(() => {
    const onPicker = () => setOpen(true);
    window.addEventListener(OPEN_PROJECT_PICKER_EVENT, onPicker);
    return () => window.removeEventListener(OPEN_PROJECT_PICKER_EVENT, onPicker);
  }, []);

  const close = () => setOpen(false);
  const atProject = !!projectId;
  const line1 = wsId ? (workspaceName ?? t('crumbs.workspace')) : t('crumbs.workspace');
  const line2 = atProject ? (projectName ?? t('crumbs.project')) : wsId ? t('context.chooseProject') : t('context.chooseWorkspace');
  const avatarId = atProject ? projectId : wsId;
  const avatarName = atProject ? projectName : workspaceName;
  const label = wsId
    ? atProject
      ? t('context.triggerProject', { workspace: line1, project: line2 })
      : t('context.triggerWorkspace', { workspace: line1 })
    : t('context.chooseWorkspace');

  return (
    <div ref={rootRef} className={variant === 'card' ? 'relative mx-2.5 mb-2 mt-1' : 'relative'}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={label}
        title={variant === 'card' ? undefined : label}
        className={`${FOCUS_RING} ${
          variant === 'card'
            ? 'flex w-full items-center gap-2.5 rounded-[10px] border border-[#ececef] bg-[#fafafa] px-2.5 py-[7px] text-left transition-colors hover:border-ink-300 dark:border-ink-800 dark:bg-ink-950/60 dark:hover:border-ink-600'
            : variant === 'rail'
              ? 'flex h-9 w-9 items-center justify-center rounded-[10px] hover:bg-ink-100 dark:hover:bg-ink-800'
              : 'inline-flex h-8 min-w-0 max-w-[128px] items-center gap-1.5 rounded-[9px] border border-[#ececef] bg-white pl-1.5 pr-2 text-[13px] font-semibold text-ink-900 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-50'
        }`}
      >
        <Avatar id={avatarId} name={avatarName} size={variant === 'chip' ? 20 : 26} />
        {variant === 'card' && (
          <>
            <span className="min-w-0 flex-1 leading-tight">
              <span className="block truncate text-[11px] text-ink-500 dark:text-ink-400">{line1}</span>
              <span className="block truncate text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">{line2}</span>
            </span>
            <ChevronsUpDown size={15} aria-hidden className="shrink-0 text-ink-400" />
          </>
        )}
        {variant === 'chip' && (
          <>
            <span className="truncate">{atProject ? line2 : wsId ? line1 : line2}</span>
            <ChevronDown size={14} aria-hidden className="shrink-0 text-ink-400" />
          </>
        )}
      </button>

      {open && (
        <SwitcherMenu
          id={menuId}
          variant={variant}
          wsId={wsId}
          projectId={projectId}
          workspaceName={workspaceName}
          userId={userId}
          onNavigate={close}
        />
      )}
    </div>
  );
}

const MENU_ITEM = `flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] text-ink-700 transition-colors hover:bg-ink-100 hover:text-ink-900 dark:text-ink-300 dark:hover:bg-ink-800 dark:hover:text-ink-50 ${FOCUS_RING}`;
const MENU_HEADING =
  'px-2.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400';

function SwitcherMenu({
  id,
  variant,
  wsId,
  projectId,
  workspaceName,
  userId,
  onNavigate,
}: {
  id: string;
  variant: ContextSwitcherProps['variant'];
  wsId?: string;
  projectId?: string;
  workspaceName?: string;
  userId: string | null;
  onNavigate: () => void;
}) {
  const { t } = useTranslation('nav');
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId!),
    enabled: !!wsId,
    staleTime: 30_000,
  });
  const workspaces = useQuery({
    queryKey: ['workspaces'],
    queryFn: workspacesApi.list,
    staleTime: 30_000,
  });
  const { canWrite } = useWorkspaceAccess(wsId);
  const loading = t('states.loading', { ns: 'common' });
  const retry = t('actions.retry', { ns: 'common' });

  const position =
    variant === 'card'
      ? 'absolute left-0 right-0 top-full mt-1.5'
      : variant === 'rail'
        ? 'absolute left-full top-0 ml-2 w-64'
        : 'fixed left-4 right-4 top-14';

  return (
    <div
      id={id}
      role="group"
      aria-label={t('context.menuLabel')}
      className={`${position} z-50 max-h-[70vh] overflow-y-auto rounded-xl border border-[#ececef] bg-white p-1.5 shadow-soft-3 dark:border-ink-800 dark:bg-ink-900`}
    >
      {wsId && (
        <>
          <div className={MENU_HEADING}>
            {t('context.projectsIn', { workspace: workspaceName ?? t('crumbs.workspace') })}
          </div>
          <ul>
            {projects.isLoading && <li className="px-2.5 py-2 text-xs text-ink-500">{loading}</li>}
            {projects.isError && (
              <li role="alert" className="flex items-center gap-2 px-2.5 py-2 text-xs text-danger-600 dark:text-danger-500">
                <span className="min-w-0 flex-1">{t('context.loadError')}</span>
                <button
                  type="button"
                  onClick={() => void projects.refetch()}
                  className={`shrink-0 rounded-md px-2 py-1 font-medium text-accent-700 hover:bg-ink-100 dark:text-accent-400 dark:hover:bg-ink-800 ${FOCUS_RING}`}
                >
                  {retry}
                </button>
              </li>
            )}
            {projects.data?.length === 0 && (
              <li className="px-2.5 py-2 text-xs text-ink-500">{t('context.noProjects')}</li>
            )}
            {projects.data?.map((p) => {
              const current = p.id === projectId;
              return (
                <li key={p.id}>
                  <Link
                    to={`/workspaces/${wsId}/projects/${p.id}`}
                    onClick={onNavigate}
                    aria-current={current ? 'true' : undefined}
                    className={`${MENU_ITEM} ${current ? 'font-medium text-ink-900 dark:text-ink-50' : ''}`}
                  >
                    <Avatar id={p.id} name={p.name} size={20} />
                    <span className="min-w-0 flex-1 truncate">{p.name}</span>
                    {current && <Check size={14} aria-hidden className="shrink-0 text-accent-600 dark:text-accent-400" />}
                  </Link>
                </li>
              );
            })}
          </ul>
          <Link to={`/workspaces/${wsId}`} onClick={onNavigate} className={MENU_ITEM}>
            <FolderKanban size={15} aria-hidden className="shrink-0 text-ink-500" />
            {t('context.allProjects')}
          </Link>
          {canWrite && (
            <Link to={`/workspaces/${wsId}?new=project`} onClick={onNavigate} className={MENU_ITEM}>
              <Plus size={15} aria-hidden className="shrink-0 text-ink-500" />
              {t('context.newProject')}
            </Link>
          )}
          <hr className="mx-0.5 my-1.5 border-0 border-t border-ink-100 dark:border-ink-800" />
        </>
      )}
      <div className={MENU_HEADING}>{t('context.workspaces')}</div>
      <ul>
        {workspaces.isLoading && <li className="px-2.5 py-2 text-xs text-ink-500">{loading}</li>}
        {workspaces.isError && (
          <li role="alert" className="flex items-center gap-2 px-2.5 py-2 text-xs text-danger-600 dark:text-danger-500">
            <span className="min-w-0 flex-1">{t('context.loadError')}</span>
            <button
              type="button"
              onClick={() => void workspaces.refetch()}
              className={`shrink-0 rounded-md px-2 py-1 font-medium text-accent-700 hover:bg-ink-100 dark:text-accent-400 dark:hover:bg-ink-800 ${FOCUS_RING}`}
            >
              {retry}
            </button>
          </li>
        )}
        {workspaces.data?.length === 0 && (
          <li className="px-2.5 py-2 text-xs text-ink-500">{t('context.noWorkspaces')}</li>
        )}
        {workspaces.data?.map((w) => {
          const current = w.id === wsId;
          return (
            <li key={w.id}>
              <Link
                to={workspaceLandingPath(userId, w.id)}
                onClick={onNavigate}
                aria-current={current ? 'true' : undefined}
                className={`${MENU_ITEM} ${current ? 'font-medium text-ink-900 dark:text-ink-50' : ''}`}
              >
                <House size={15} aria-hidden className="shrink-0 text-ink-500" />
                <span className="min-w-0 flex-1 truncate">{w.name}</span>
                {current && <Check size={14} aria-hidden className="shrink-0 text-accent-600 dark:text-accent-400" />}
              </Link>
            </li>
          );
        })}
      </ul>
      <Link to="/" onClick={onNavigate} className={MENU_ITEM}>
        <LayoutGrid size={15} aria-hidden className="shrink-0 text-ink-500" />
        {t('context.allWorkspaces')}
      </Link>
    </div>
  );
}
