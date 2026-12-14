import { DemoBanner } from '@/components/Demo';
import { TransferBanner } from '@/components/TransferBanner';
import { OfflineBanner } from '@/components/workspace/OfflineBanner';
import { MfaRequiredBanner } from '@/components/workspace/MfaRequiredBanner';
import { Suspense, lazy, useMemo, type ComponentType } from 'react';
import { FullPageLoader } from '@/components/FullPageState';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import { signOut } from '@/state/session';
import { APP_NAME, LEARN_URL, SITE_HOST, SITE_URL } from '@/config';
import { authApi, projectsApi, workspacesApi } from '@/api/endpoints';
import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import {
  Activity,
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  GraduationCap,
  Globe,
  Key,
  LogOut,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  ShieldCheck,
  Sun,
  UserCog,
  type LucideIcon,
} from 'lucide-react';
import { CommandPalette } from '@/components/CommandPalette';
import { AIAdvisorWidget } from '@/components/AIAdvisorWidget';
import { BrandMark } from '@/components/BrandMark';
import { ContextSwitcher } from '@/components/ContextSwitcher';
import { MobileTabBar, type TabGroup, type TabItem } from '@/components/MobileTabBar';
import { resolveTheme, useUIPrefs } from '@/state/uiPrefs';
import { LanguagePicker, ThemePicker } from '@/components/PreferencePickers';
import { Breadcrumbs, BreadcrumbHost } from '@/nav/Breadcrumbs';
import { useBreadcrumbs } from '@/nav/useBreadcrumbs';
import { parentCrumb, sectionHref } from '@/nav/resolve';
import {
  SETTINGS_NAV,
  groupOfSection,
  navGroup,
  type NavGroupId,
  type NavItemDef,
  type NavLevel,
  type NavSection,
} from '@/nav/routes';
import { isGroupOpen, navLayoutFor } from '@/nav/personas';
import { useNavGroupsOpen, usePersonas } from '@/state/uiState';
import { useTrackRecents } from '@/nav/useTrackRecents';
import { resolveNavTarget } from '@/nav/stableNav';
import { useNavContext } from '@/nav/useNavContext';
import { DownloadTray } from '@/components/DownloadTray';
import { usePipelinePlacesSync } from '@/hooks/usePipelinePlaces';
import {
  forgetProject,
  landingPath,
  readNavMemory,
  useTrackLastProject,
} from '@/nav/lastProject';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/** Help centre (public docs on the marketing site). */
const HELP_URL = `${SITE_URL}/docs`;

/** One resolved sidebar / tab bar destination. */
interface ShellItem {
  key: string;
  section: NavSection;
  label: string;
  icon: LucideIcon;
  to: string;
  active: boolean;
  /** The page arrives with a later update (placeholder route). */
  soon?: boolean;
}

/** One resolved sidebar group. */
interface ShellGroup {
  id: NavGroupId;
  label: string;
  icon: LucideIcon;
  items: ShellItem[];
  /** Shows its items (preset, the person's own choice, or holds the current page). */
  open: boolean;
  /** Holds the current page. */
  active: boolean;
}

/**
 * Seam for inbox-activity: its `<InboxBell/>` (components/inbox/InboxBell.tsx)
 * mounts in the top bar as soon as the file exists, with no import error before.
 */
const inboxBellModules = import.meta.glob<{ InboxBell?: ComponentType }>('./inbox/InboxBell.tsx');
const inboxBellLoader = Object.values(inboxBellModules)[0];
const InboxBell = inboxBellLoader
  ? lazy(async () => {
      const m = await inboxBellLoader();
      return { default: m.InboxBell ?? (() => null) };
    })
  : null;

/**
 * Authenticated app shell (spec 2.3).
 *
 * - Sidebar (md and up, 232px, collapsible to a 56px rail): brand, context
 *   switcher (workspace -> project), seven groups (Home, Data, Analyze, Build,
 *   AI, Ship, Automate; nav-personas) ordered and opened by the person's
 *   persona preset, footer with Settings, Help and the user menu. The rail
 *   shows one icon per group.
 * - Top bar: the registry breadcrumb, search (Ctrl K) and a theme toggle;
 *   under md also an up-arrow to the breadcrumb parent and a compact context
 *   chip.
 * - Under md a bottom tab bar replaces the sidebar (`MobileTabBar`): Home
 *   plus the persona's three groups, and "More" with every group.
 *
 * The active item comes from the route registry's section, so flat URLs
 * (`/runs/:id`, `/deployments/:id`) highlight the right item.
 */
export function Layout() {
  const location = useLocation();
  const setUser = useAuthStore((s) => s.setUser);
  const user = useAuthStore((s) => s.user);
  const { t } = useTranslation('nav');

  const me = useQuery({
    queryKey: ['auth', 'me'],
    queryFn: authApi.me,
    staleTime: 60_000,
    enabled: useAuthStore.getState().accessToken !== null,
  });
  useEffect(() => {
    if (me.data) setUser(me.data);
  }, [me.data, setUser]);

  const nav = useNavContext();
  useTrackLastProject();
  useTrackRecents();
  usePipelinePlacesSync(nav.level === 'project' ? nav.projectId : undefined);
  const landing = useLandingRedirect(!me.isFetching);

  const workspaces = useQuery({
    queryKey: ['workspaces'],
    queryFn: workspacesApi.list,
    staleTime: 30_000,
  });

  // The context the shell shows. Off the workspace/project levels (workspace
  // list, account, platform admin) keep the last workspace in view, if it
  // still exists, so the nav does not vanish.
  const offLevel = nav.level !== 'workspace' && nav.level !== 'project';
  const remembered = offLevel && user?.id ? readNavMemory(user.id).lastWorkspace : undefined;
  const ctxWsId =
    nav.wsId ?? (remembered && workspaces.data?.some((w) => w.id === remembered) ? remembered : undefined);
  const ctxProjectId = nav.level === 'project' ? nav.projectId : undefined;
  const ctxLevel: NavLevel = ctxProjectId ? 'project' : ctxWsId ? 'workspace' : nav.level;
  const workspaceName =
    nav.entities.workspace?.name ?? workspaces.data?.find((w) => w.id === ctxWsId)?.name;
  const projectName = ctxProjectId ? nav.entities.project?.name : undefined;

  // The items never change with the screen; only the targets do.
  const rememberedProjectId =
    !ctxProjectId && ctxWsId && user?.id ? readNavMemory(user.id).byWorkspace[ctxWsId] : undefined;
  // Same query as the context switcher, so it is fetched once.
  const wsProjects = useQuery({
    queryKey: ['projects', ctxWsId],
    queryFn: () => projectsApi.list(ctxWsId!),
    enabled: !!ctxWsId,
    staleTime: 30_000,
  });
  const projectIds = wsProjects.data?.map((p) => p.id);
  const toItem = (d: NavItemDef): ShellItem => ({
    key: d.section,
    section: d.section,
    label: t(`sections.${d.label}`),
    icon: d.icon,
    to: resolveNavTarget(d, { wsId: ctxWsId, projectId: ctxProjectId, rememberedProjectId, projectIds }).to,
    active: nav.section === d.section,
    soon: d.placeholder,
  });

  // Persona preset: group order, open groups, mobile tabs (nothing hidden).
  const { personas } = usePersonas();
  const layout = useMemo(() => navLayoutFor(personas), [personas]);
  const [manualOpen, setGroupOpen] = useNavGroupsOpen();
  const activeGroup = groupOfSection(nav.section);
  const groups: ShellGroup[] = layout.order.map((id) => {
    const def = navGroup(id);
    return {
      id,
      label: t(`groups.${def.label}`),
      icon: def.icon,
      items: def.items.map(toItem),
      open: isGroupOpen(id, layout, manualOpen, activeGroup),
      active: activeGroup === id,
    };
  });
  const settings: ShellItem | null = ctxWsId
    ? {
        key: 'settings',
        section: 'settings',
        label: t(`sections.${SETTINGS_NAV.label}`),
        icon: SETTINGS_NAV.icon,
        to: sectionHref(SETTINGS_NAV.routeId, { wsId: ctxWsId }, 'workspace') ?? '/',
        active: nav.section === 'settings',
      }
    : null;
  // The brand goes to the workspace Home (role home) once there is a workspace.
  const homeTo = ctxWsId ? `/workspaces/${ctxWsId}` : landingPath(user?.id);

  // Revokes the session, wipes cached data and per-user storage, and signs
  // out other tabs; the route gate then lands this tab on /login.
  const logout = () => void signOut();

  const collapsed = useSidebarCollapsed();
  const setSidebar = useUIPrefs((s) => s.setSidebar);
  const mainRef = useRef<HTMLElement>(null);
  useFocusPageHeadingOnNavigate(location.pathname, mainRef);

  const switcher = (variant: 'card' | 'rail' | 'chip') => (
    <ContextSwitcher
      variant={variant}
      wsId={ctxWsId}
      projectId={ctxProjectId}
      workspaceName={workspaceName}
      projectName={projectName}
    />
  );

  // Mobile: Home + the persona's three groups, then More (every group, Settings, account links).
  const groupTab = (g: ShellGroup): TabItem => {
    const target = g.items.find((i) => i.active) ?? g.items[0]!;
    return { key: `group-${g.id}`, label: g.label, icon: g.icon, to: target.to, active: g.active };
  };
  const homeItem = groups.find((g) => g.id === 'home')!.items[0]!;
  const mobileTabs: TabItem[] = [
    { ...homeItem, active: homeItem.active },
    ...layout.mobile.map((id) => groupTab(groups.find((g) => g.id === id)!)),
  ];
  const mobileMore: TabGroup[] = [
    ...groups.map((g) => ({ key: g.id, label: g.label, items: g.items })),
    ...(settings ? [{ key: 'settings', label: settings.label, items: [settings] }] : []),
  ];

  return (
    <BreadcrumbHost>
      <div className="min-h-screen flex bg-canvas dark:bg-ink-950">
        <a
          href="#main-content"
          onClick={(e) => {
            e.preventDefault();
            mainRef.current?.focus();
          }}
          className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-ink-900 focus:shadow-soft-3 dark:focus:bg-ink-900 dark:focus:text-ink-50"
        >
          {t('skipToContent', { ns: 'common' })}
        </a>

        {/* ─── Sidebar ─────────────────────────────────────────────── */}
        {/* h-screen sticky keeps the footer pinned while long pages scroll. */}
        <aside
          data-collapsed={collapsed}
          aria-label={t('sidebarLabel')}
          className={`hidden md:flex md:h-screen md:sticky md:top-0 shrink-0 flex-col border-r border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 transition-[width] duration-150 ${
            collapsed ? 'w-14 items-center' : 'w-[232px]'
          }`}
        >
          <div
            className={`shrink-0 flex items-center ${
              collapsed ? 'flex-col gap-2 pt-3.5 pb-2' : 'justify-between gap-2 pl-4 pr-2.5 pt-3.5 pb-2.5'
            }`}
          >
            <Link
              to={homeTo}
              aria-label={t('home', { app: APP_NAME })}
              title={t('home', { app: APP_NAME })}
              className={`inline-flex rounded-[8px] ${FOCUS_RING}`}
            >
              <BrandMark size={32} aria-hidden />
            </Link>
            <button
              type="button"
              onClick={() => setSidebar(!collapsed)}
              aria-label={collapsed ? t('expandSidebar') : t('collapseSidebar')}
              title={collapsed ? t('expandSidebar') : t('collapseSidebar')}
              className={`h-8 w-8 shrink-0 rounded-[9px] flex items-center justify-center text-ink-400 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-500 dark:hover:bg-ink-800 dark:hover:text-ink-50 transition-colors ${FOCUS_RING}`}
            >
              {collapsed ? (
                <PanelLeftOpen size={16} strokeWidth={1.75} aria-hidden />
              ) : (
                <PanelLeftClose size={16} strokeWidth={1.75} aria-hidden />
              )}
            </button>
          </div>

          {switcher(collapsed ? 'rail' : 'card')}

          <nav
            aria-label={t('mainLabel')}
            className={`flex-1 min-h-0 w-full overflow-y-auto scrollbar-hover-only pb-3 pt-1 ${
              collapsed ? 'flex flex-col items-center gap-1.5' : 'px-2.5'
            }`}
          >
            {collapsed ? (
              <ul className="flex flex-col items-center gap-1.5">
                {groups.map((g) => {
                  const target = g.items.find((i) => i.active) ?? g.items[0]!;
                  return (
                    <li key={g.id}>
                      <SidebarLink
                        item={{ key: g.id, section: target.section, label: g.label, icon: g.icon, to: target.to, active: g.active }}
                        collapsed
                        current={g.active && target.active}
                      />
                    </li>
                  );
                })}
              </ul>
            ) : (
              <ul className="space-y-1">
                {groups.map((g) => (
                  <li key={g.id}>
                    <SidebarGroup group={g} onToggle={(open) => setGroupOpen(g.id, open)} />
                  </li>
                ))}
              </ul>
            )}
          </nav>

          <div
            className={`shrink-0 border-t border-[#ececef] dark:border-ink-800 w-full py-2 ${
              collapsed ? 'flex flex-col items-center gap-1.5' : 'px-2.5 space-y-0.5'
            }`}
          >
            {settings && <SidebarLink item={settings} collapsed={collapsed} />}
            <a
              href={HELP_URL}
              target="_blank"
              rel="noreferrer"
              title={collapsed ? t('help') : undefined}
              aria-label={collapsed ? t('help') : undefined}
              className={navItemClass(false, collapsed)}
            >
              <CircleHelp size={collapsed ? 18 : 17} strokeWidth={1.75} aria-hidden className="shrink-0" />
              {!collapsed && <span className="truncate">{t('help')}</span>}
            </a>
            <Link
              to="/status"
              title={collapsed ? t('serviceStatus') : undefined}
              aria-label={collapsed ? t('serviceStatus') : undefined}
              className={navItemClass(false, collapsed)}
            >
              <Activity size={collapsed ? 18 : 17} strokeWidth={1.75} aria-hidden className="shrink-0" />
              {!collapsed && <span className="truncate">{t('serviceStatus')}</span>}
            </Link>
            <a
              href={LEARN_URL}
              target="_blank"
              rel="noreferrer"
              title={collapsed ? t('learning') : undefined}
              aria-label={collapsed ? t('learning') : undefined}
              className={navItemClass(false, collapsed)}
            >
              <GraduationCap size={collapsed ? 18 : 17} strokeWidth={1.75} aria-hidden className="shrink-0" />
              {!collapsed && <span className="truncate">{t('learning')}</span>}
            </a>
            <UserMenuButton
              user={user}
              collapsed={collapsed}
              isSuperuser={!!user?.is_superuser}
              onLogout={logout}
            />
          </div>
        </aside>

        {/* ─── Main column ─────────────────────────────────────────── */}
        <div className="flex-1 flex flex-col min-w-0">
          <DemoBanner user={me.data ?? user} />
          <TransferBanner />
          <OfflineBanner />
          <MfaRequiredBanner />
          <TopBar mobileSwitcher={switcher('chip')} />

          <main
            id="main-content"
            ref={mainRef}
            tabIndex={-1}
            className="flex-1 overflow-y-auto px-4 pt-5 pb-[92px] sm:px-6 sm:pt-6 md:pb-20 md:pr-16 focus:outline-none"
          >
            <div className="mx-auto w-full max-w-[1280px]">
              {/* Lazy pages load here, so the shell stays put while a chunk arrives. */}
              <Suspense fallback={<FullPageLoader />}>{landing ? <FullPageLoader /> : <Outlet />}</Suspense>
            </div>
          </main>
        </div>

        <MobileTabBar
          tabs={mobileTabs}
          moreGroups={mobileMore}
          sheetFooter={
            <AccountLinks
              user={user}
              isSuperuser={!!user?.is_superuser}
              onLogout={logout}
              onClose={() => undefined}
              variant="sheet"
            />
          }
        />

        <CommandPalette
          level={ctxLevel}
          wsId={ctxWsId}
          projectId={ctxProjectId}
          workspaceName={workspaceName}
          projectName={projectName}
        />
        <DownloadTray />
        <AIAdvisorWidget />
      </div>
    </BreadcrumbHost>
  );
}

// ─── Last-project landing ──────────────────────────────────────────

/**
 * Entering the app on `/` (after sign-in, a reload, a bookmark) lands on the
 * last visited project when it still opens, else the last workspace's
 * Projects page (or the only workspace), else stays on the workspace list.
 * Only the first render of the shell redirects: picking "All workspaces"
 * inside the app shows the list. Returns true while deciding.
 *
 * `meSettled` is false while the signed-in user is still loading (the memory
 * is per user).
 */
function useLandingRedirect(meSettled: boolean): boolean {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const [pending, setPending] = useState(() => pathname === '/');
  const mem = pending && userId ? readNavMemory(userId) : null;
  const last = mem?.last;

  const project = useQuery({
    queryKey: ['projects', last?.wsId, last?.projectId],
    queryFn: () => projectsApi.get(last!.wsId, last!.projectId),
    enabled: pending && !!last,
    retry: false,
  });
  const workspaces = useQuery({
    queryKey: ['workspaces'],
    queryFn: workspacesApi.list,
    staleTime: 30_000,
    enabled: pending && !!userId,
  });

  useEffect(() => {
    if (!pending) return;
    if (pathname !== '/') {
      setPending(false);
      return;
    }
    if (!userId) {
      if (meSettled) setPending(false);
      return;
    }
    if (last) {
      if (project.isLoading) return;
      if (project.data) {
        setPending(false);
        navigate(`/workspaces/${last.wsId}/projects/${last.projectId}`, { replace: true });
        return;
      }
      const status = (project.error as { response?: { status?: number } } | null)?.response?.status;
      if (status === 403 || status === 404) forgetProject(userId, last.projectId);
    }
    if (workspaces.isLoading) return;
    const list = workspaces.data ?? [];
    const wsTarget =
      mem?.lastWorkspace && list.some((w) => w.id === mem.lastWorkspace)
        ? mem.lastWorkspace
        : list.length === 1
          ? list[0]!.id
          : undefined;
    setPending(false);
    if (wsTarget) navigate(`/workspaces/${wsTarget}`, { replace: true });
  }, [
    pending,
    pathname,
    userId,
    meSettled,
    last,
    mem?.lastWorkspace,
    project.isLoading,
    project.data,
    project.error,
    workspaces.isLoading,
    workspaces.data,
    navigate,
  ]);

  return pending;
}

// ─── Top bar ───────────────────────────────────────────────────────

function TopBar({ mobileSwitcher }: { mobileSwitcher: ReactNode }) {
  const { t } = useTranslation('nav');
  const up = parentCrumb(useBreadcrumbs());
  const theme = useUIPrefs((s) => s.theme);
  const setTheme = useUIPrefs((s) => s.setTheme);
  const dark = resolveTheme(theme) === 'dark';
  const ThemeIcon = dark ? Sun : Moon;
  const themeLabel = dark ? t('theme.toLight') : t('theme.toDark');
  const openPalette = () =>
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }));

  return (
    <header className="sticky top-0 z-20 h-[52px] shrink-0 flex items-center gap-2 px-4 md:gap-2.5 md:px-6 border-b border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900">
      {up?.to && (
        <Link
          to={up.to}
          aria-label={t('core.upTo', { label: up.label })}
          title={t('core.upTo', { label: up.label })}
          className={`md:hidden -ml-1.5 h-9 w-9 shrink-0 rounded-[10px] flex items-center justify-center text-ink-600 dark:text-ink-300 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
        >
          <ArrowLeft size={18} aria-hidden />
        </Link>
      )}
      <div className="md:hidden min-w-0 shrink">{mobileSwitcher}</div>
      <Breadcrumbs className="flex-1 overflow-hidden" />
      <div className="ml-auto flex shrink-0 items-center gap-1.5">
        {InboxBell && (
          <Suspense fallback={null}>
            <InboxBell />
          </Suspense>
        )}
        <button
          type="button"
          onClick={openPalette}
          title={t('openCommandPalette')}
          className={`hidden md:inline-flex items-center gap-2 rounded-lg border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 px-2.5 py-1.5 text-xs text-ink-600 dark:text-ink-400 hover:bg-ink-50 dark:hover:bg-ink-800 hover:text-ink-900 dark:hover:text-ink-50 transition-colors ${FOCUS_RING}`}
        >
          <Search size={14} aria-hidden />
          <span>{t('search')}</span>
          <span className="kbd ml-2">{t('searchShortcut')}</span>
        </button>
        <button
          type="button"
          onClick={openPalette}
          aria-label={t('openCommandPalette')}
          className={`md:hidden h-9 w-9 rounded-[10px] flex items-center justify-center text-ink-600 dark:text-ink-300 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
        >
          <Search size={17} aria-hidden />
        </button>
        <button
          type="button"
          onClick={() => setTheme(dark ? 'light' : 'dark')}
          aria-label={themeLabel}
          title={themeLabel}
          className={`h-9 w-9 rounded-[10px] flex items-center justify-center text-ink-600 dark:text-ink-300 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
        >
          <ThemeIcon size={17} aria-hidden />
        </button>
      </div>
    </header>
  );
}

// ─── Sidebar primitives ────────────────────────────────────────────

function navItemClass(active: boolean, collapsed: boolean): string {
  const tone = active
    ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-400'
    : 'text-ink-600 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50';
  return collapsed
    ? `h-9 w-9 shrink-0 rounded-[10px] flex items-center justify-center transition-colors ${FOCUS_RING} ${tone}`
    : `w-full flex items-center gap-2.5 rounded-[9px] px-2.5 py-[7px] text-[13.5px] font-medium transition-colors ${FOCUS_RING} ${tone}`;
}

/** "Soon" next to an item whose page arrives with a later update (visual only; the page says it in full). */
function SoonBadge() {
  const { t } = useTranslation('nav');
  return (
    <span
      aria-hidden
      className="ml-auto shrink-0 rounded bg-ink-100 px-1.5 text-[10px] font-semibold uppercase tracking-wide text-ink-500 dark:bg-ink-800 dark:text-ink-400"
    >
      {t('soonBadge')}
    </span>
  );
}

function SidebarLink({
  item,
  collapsed,
  current = item.active,
  sub = false,
}: {
  item: ShellItem;
  collapsed: boolean;
  /** Marked as the current page (a parent whose sub-page is open is highlighted but not current). */
  current?: boolean;
  /** A page listed under a section item: smaller, indented. */
  sub?: boolean;
}) {
  const inner = (
    <>
      <item.icon size={collapsed ? 18 : sub ? 15 : 17} strokeWidth={1.75} aria-hidden className="shrink-0" />
      {!collapsed && <span className="truncate">{item.label}</span>}
      {!collapsed && item.soon && <SoonBadge />}
    </>
  );
  const cls = navItemClass(item.active, collapsed);
  return (
    <Link
      to={item.to}
      aria-current={current ? 'page' : undefined}
      title={collapsed ? item.label : undefined}
      aria-label={collapsed ? item.label : undefined}
      className={sub && !collapsed ? cls.replace('py-[7px] text-[13.5px]', 'py-[5px] text-[13px]') : cls}
    >
      {inner}
    </Link>
  );
}

/** A sidebar group: a heading that opens / closes it, then its items. */
function SidebarGroup({ group, onToggle }: { group: ShellGroup; onToggle: (open: boolean) => void }) {
  const { t } = useTranslation('nav');
  const listId = `nav-group-${group.id}`;
  const Chevron = group.open ? ChevronDown : ChevronRight;
  return (
    <div>
      <button
        type="button"
        onClick={() => onToggle(!group.open)}
        aria-expanded={group.open}
        aria-controls={listId}
        title={t('groupToggle', { group: group.label })}
        className={`flex w-full items-center gap-1.5 rounded-md px-2.5 pb-1 pt-2 text-left text-[11px] font-semibold uppercase tracking-wider transition-colors ${FOCUS_RING} ${
          group.active ? 'text-accent-700 dark:text-accent-400' : 'text-ink-500 hover:text-ink-800 dark:text-ink-400 dark:hover:text-ink-100'
        }`}
      >
        <span className="flex-1 truncate">{group.label}</span>
        <Chevron size={13} aria-hidden className="shrink-0" />
      </button>
      {group.open && (
        <ul id={listId} aria-label={group.label} className="space-y-0.5">
          {group.items.map((i) => (
            <li key={i.key}>
              <SidebarLink item={i} collapsed={false} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ─── Sidebar route-change focus ────────────────────────────────────

/**
 * After an in-app navigation (not the first render), move focus to the new
 * page's `h1` so keyboard and screen-reader users land on the content instead
 * of staying on the link they activated. Falls back to `<main>` while the page
 * is still loading. Skipped when something inside `<main>` already has focus
 * (a page that autofocuses a field) or a dialog is open.
 */
function useFocusPageHeadingOnNavigate(pathname: string, mainRef: RefObject<HTMLElement | null>) {
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const frame = requestAnimationFrame(() => {
      const main = mainRef.current;
      if (!main) return;
      const active = document.activeElement;
      if (active && active !== document.body && main.contains(active)) return;
      if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      const h1 = main.querySelector<HTMLElement>('h1');
      if (h1) {
        if (!h1.hasAttribute('tabindex')) h1.setAttribute('tabindex', '-1');
        h1.focus({ preventScroll: true });
      } else {
        main.focus({ preventScroll: true });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [pathname, mainRef]);
}

// ─── Sidebar collapse ──────────────────────────────────────────────

const XL_QUERY = '(min-width: 1280px)';

function isWide(): boolean {
  return typeof window === 'undefined' || typeof window.matchMedia !== 'function'
    ? true
    : window.matchMedia(XL_QUERY).matches;
}

/** An explicit user choice wins; otherwise collapse below 1280px. */
function useSidebarCollapsed(): boolean {
  const pref = useUIPrefs((s) => s.sidebarCollapsed);
  const [wide, setWide] = useState(isWide);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia(XL_QUERY);
    const on = () => setWide(mq.matches);
    on();
    mq.addEventListener?.('change', on);
    return () => mq.removeEventListener?.('change', on);
  }, []);
  return pref ?? !wide;
}

// ─── User menu ─────────────────────────────────────────────────────

type MenuUser = { email?: string; display_name?: string | null } | null | undefined;

const LEGAL_LINKS = [
  { to: '/legal/terms', key: 'terms' },
  { to: '/legal/privacy', key: 'privacy' },
  { to: '/legal/cookies', key: 'cookies' },
] as const;

function UserMenuButton({
  user,
  collapsed,
  isSuperuser,
  onLogout,
}: {
  user: MenuUser;
  collapsed: boolean;
  isSuperuser: boolean;
  onLogout: () => void;
}) {
  const { t } = useTranslation('nav');
  const [open, setOpen] = useState(false);
  const btnRef = useRef<HTMLButtonElement>(null);
  const close = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) btnRef.current?.focus();
  }, []);
  const name = user?.display_name ?? user?.email ?? t('userMenu.label');
  return (
    <div className="relative">
      <button
        type="button"
        ref={btnRef}
        onClick={() => setOpen((v) => !v)}
        title={user?.email ?? t('userMenu.label')}
        aria-label={t('userMenu.trigger')}
        aria-haspopup="true"
        aria-expanded={open}
        className={`h-9 rounded-[9px] flex items-center gap-2.5 hover:bg-ink-100 dark:hover:bg-ink-800 transition-colors ${FOCUS_RING} ${
          collapsed ? 'w-9 justify-center' : 'w-full px-2 text-left'
        }`}
      >
        <span className="h-6 w-6 shrink-0 rounded-full bg-accent-600 text-white text-[11px] font-semibold flex items-center justify-center">
          {name.slice(0, 1).toUpperCase()}
        </span>
        {!collapsed && (
          <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-ink-700 dark:text-ink-200">{name}</span>
        )}
      </button>
      {open && <UserMenu user={user} isSuperuser={isSuperuser} onClose={close} onLogout={onLogout} />}
    </div>
  );
}

function UserMenu({
  user,
  isSuperuser,
  onClose,
  onLogout,
}: {
  user: MenuUser;
  isSuperuser: boolean;
  /** `restoreFocus` is true only for keyboard dismissal (Escape). */
  onClose: (restoreFocus: boolean) => void;
  onLogout: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { t } = useTranslation('nav');

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose(true);
    };
    const timer = setTimeout(() => document.addEventListener('click', onDoc), 0);
    document.addEventListener('keydown', onKey);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('click', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [onClose]);

  return (
    <div
      ref={ref}
      role="group"
      aria-label={t('userMenu.label')}
      className="absolute bottom-0 left-full ml-2 w-64 z-50 rounded-xl border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 shadow-soft-3 py-1 text-sm"
    >
      {user?.email && (
        <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800">
          <div className="font-medium text-ink-800 dark:text-ink-100 truncate">{user.display_name ?? user.email}</div>
          <div className="text-xs text-ink-500 truncate">{user.email}</div>
        </div>
      )}
      <AccountLinks
        user={user}
        isSuperuser={isSuperuser}
        onLogout={onLogout}
        onClose={() => onClose(false)}
        variant="popover"
      />
    </div>
  );
}

/** Account, API keys, Platform admin, preferences, sign out: user menu and mobile More sheet. */
function AccountLinks({
  user,
  isSuperuser,
  onLogout,
  onClose,
  variant,
}: {
  user: MenuUser;
  isSuperuser: boolean;
  onLogout: () => void;
  onClose: () => void;
  variant: 'popover' | 'sheet';
}) {
  const { t } = useTranslation('nav');
  const sheet = variant === 'sheet';
  const row = sheet
    ? `flex w-full items-center gap-3 rounded-[10px] p-3 text-left text-[14px] font-medium text-ink-700 hover:bg-ink-100 dark:text-ink-200 dark:hover:bg-ink-800 ${FOCUS_RING}`
    : `w-full text-left flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800 ${FOCUS_RING}`;
  const iconSize = sheet ? 19 : 14;
  const divider = sheet ? 'my-2 border-t border-ink-100 dark:border-ink-800' : 'border-t border-ink-100 dark:border-ink-800';

  return (
    <>
      <div className={sheet ? '' : 'py-1'}>
        {sheet && <div className={divider} />}
        <Link to="/account" onClick={onClose} className={row}>
          <UserCog size={iconSize} aria-hidden />
          {t('userMenu.account')}
        </Link>
        <Link to="/account?tab=api-keys" onClick={onClose} className={row}>
          <Key size={iconSize} aria-hidden />
          {t('userMenu.apiKeys')}
        </Link>
        {isSuperuser && (
          <Link to="/admin/users" onClick={onClose} className={row}>
            <ShieldCheck size={iconSize} aria-hidden />
            {t('userMenu.platformAdmin')}
          </Link>
        )}
        {sheet && (
          <a href={HELP_URL} target="_blank" rel="noreferrer" onClick={onClose} className={row}>
            <CircleHelp size={iconSize} aria-hidden />
            {t('help')}
          </a>
        )}
        {sheet && (
          <Link to="/status" onClick={onClose} className={row}>
            <Activity size={iconSize} aria-hidden />
            {t('serviceStatus')}
          </Link>
        )}
        {sheet && (
          <a href={LEARN_URL} target="_blank" rel="noreferrer" onClick={onClose} className={row}>
            <GraduationCap size={iconSize} aria-hidden />
            {t('learning')}
          </a>
        )}
      </div>

      <div className={`${divider} px-3 py-2 space-y-2`}>
        {!sheet && (
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1.5">
              {t('theme.label', { ns: 'common' })}
            </div>
            <ThemePicker />
          </div>
        )}
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1.5">
            {t('language.label', { ns: 'common' })}
          </div>
          <LanguagePicker />
        </div>
      </div>

      <div className={divider} />
      {sheet && user?.email && (
        <div className="px-3 pb-1 pt-1 text-xs text-ink-500 dark:text-ink-400 truncate">{user.email}</div>
      )}
      <button type="button" onClick={onLogout} className={row}>
        <LogOut size={iconSize} aria-hidden />
        {t('userMenu.signOut')}
      </button>
      {!sheet && (
        <>
          <a href={SITE_URL} onClick={onClose} className={row}>
            <Globe size={iconSize} aria-hidden />
            {t('app.visitSite', { ns: 'common', site: SITE_HOST })}
          </a>
          <div className="border-t border-ink-100 dark:border-ink-800 px-3 py-2 flex items-center gap-3 text-xs text-ink-500">
            {LEGAL_LINKS.map((l) => (
              <Link
                key={l.to}
                to={l.to}
                onClick={onClose}
                className="hover:text-ink-900 dark:hover:text-ink-50 transition-colors"
              >
                {t(`legal.${l.key}`, { ns: 'common' })}
              </Link>
            ))}
          </div>
        </>
      )}
    </>
  );
}
