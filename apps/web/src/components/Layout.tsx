import { Suspense } from 'react';
import { FullPageLoader } from '@/components/FullPageState';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import { signOut } from '@/state/session';
import { APP_NAME, SITE_HOST, SITE_URL } from '@/config';
import {
  authApi,
  deploymentsApi,
  runsApi,
  workspacesApi,
} from '@/api/endpoints';
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  Activity,
  Boxes,
  Check,
  ChevronDown,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
  CircleCheck,
  Clock,
  Database,
  Folder,
  Settings,
  Puzzle,
  Gauge,
  GitBranch,
  Globe,
  House,
  Key,
  KeyRound,
  Layers,
  Menu,
  LayoutDashboard,
  LayoutGrid,
  LayoutTemplate,
  Lightbulb,
  LogOut,
  Network,
  Plug,
  Rocket,
  ScrollText,
  Search,
  Sparkles,
  TrendingUp,
  UserCog,
  Users,
  Webhook,
  X,
  type LucideIcon,
} from 'lucide-react';
import { CommandPalette } from '@/components/CommandPalette';
import { AIAdvisorWidget } from '@/components/AIAdvisorWidget';
import { useUIPrefs } from '@/state/uiPrefs';
import { LanguagePicker, ThemePicker } from '@/components/PreferencePickers';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/**
 * Authenticated app shell: labeled 232px sidebar (collapsible to a 56px
 * icon rail) + content pane.
 *
 * Destinations are grouped under small section headers (Build, Models,
 * Automation, Workspace, Admin). Collapsed, every item is an icon with its
 * label as tooltip and aria-label. The light/dark/system theme picker and the
 * legal links live in the user menu at the bottom of the sidebar.
 */
export function Layout() {
  const location = useLocation();
  const setUser = useAuthStore((s) => s.setUser);
  const user = useAuthStore((s) => s.user);

  // Most routes embed the workspace ID directly in the URL. `/runs/:id` is
  // a flat path — fall back to the workspace_id the backend serialises onto
  // the Run response so the rail keeps its context.
  const wsFromUrl = useMemo<string | undefined>(() => {
    const m = location.pathname.match(/\/workspaces\/([^/]+)/);
    return m ? m[1] : undefined;
  }, [location.pathname]);

  const runIdFromUrl = useMemo<string | undefined>(() => {
    const m = location.pathname.match(/^\/runs\/([^/]+)/);
    return m ? m[1] : undefined;
  }, [location.pathname]);

  const deploymentIdFromUrl = useMemo<string | undefined>(() => {
    const m = location.pathname.match(/^\/deployments\/([^/]+)/);
    return m ? m[1] : undefined;
  }, [location.pathname]);

  const runForCtx = useQuery({
    queryKey: ['runs', runIdFromUrl],
    queryFn: () => runsApi.get(runIdFromUrl!),
    enabled: !!runIdFromUrl && !wsFromUrl,
    staleTime: 60_000,
  });

  const deploymentForCtx = useQuery({
    queryKey: ['deployments', deploymentIdFromUrl],
    queryFn: () => deploymentsApi.get(deploymentIdFromUrl!),
    enabled: !!deploymentIdFromUrl && !wsFromUrl,
    staleTime: 60_000,
  });

  const activeWsId =
    wsFromUrl ??
    runForCtx.data?.workspace_id ??
    deploymentForCtx.data?.workspace_id ??
    undefined;

  const me = useQuery({
    queryKey: ['auth', 'me'],
    queryFn: authApi.me,
    staleTime: 60_000,
    enabled: useAuthStore.getState().accessToken !== null,
  });
  useEffect(() => {
    if (me.data) setUser(me.data);
  }, [me.data, setUser]);

  // Revokes the session, wipes cached data and per-user storage, and signs
  // out other tabs; the route gate then lands this tab on /login.
  const logout = () => void signOut();

  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const userBtnRef = useRef<HTMLButtonElement>(null);
  const closeUserMenu = useCallback((restoreFocus: boolean) => {
    setUserMenuOpen(false);
    if (restoreFocus) userBtnRef.current?.focus();
  }, []);
  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  const { t } = useTranslation('nav');
  const navGroups = buildNavGroups(t, activeWsId, !!user?.is_superuser);
  const collapsed = useSidebarCollapsed();
  const setSidebar = useUIPrefs((s) => s.setSidebar);
  const [closedGroups, toggleGroup] = useClosedGroups();
  const mainRef = useRef<HTMLElement>(null);
  useFocusPageHeadingOnNavigate(location.pathname, mainRef);

  return (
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
      {/* h-screen sticky top-0 keeps the sidebar exactly viewport-high so the
          bottom-pinned user menu never scrolls away with long pages. */}
      <aside
        data-collapsed={collapsed}
        className={`hidden md:flex md:h-screen md:sticky md:top-0 shrink-0 flex-col border-r border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 transition-[width] duration-150 ${
          collapsed ? 'w-14 items-center' : 'w-[232px]'
        }`}
      >
        <Link
          to="/"
          title={t('home')}
          aria-label={t('home')}
          className={`shrink-0 flex items-center gap-2.5 mt-3.5 mb-3 ${collapsed ? '' : 'px-4'}`}
        >
          <span
            aria-hidden
            className="block h-[30px] w-[30px] rounded-[9px] shrink-0"
            style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
          />
          {!collapsed && (
            <span className="text-[15px] font-semibold text-ink-900 dark:text-ink-50 truncate">
              {APP_NAME}
            </span>
          )}
        </Link>

        <nav
          aria-label={t('mainLabel')}
          className={`flex-1 min-h-0 w-full overflow-y-auto scrollbar-hover-only pb-3 ${
            collapsed ? 'flex flex-col items-center gap-1.5' : 'px-2.5'
          }`}
        >
          {navGroups.map((g, gi) =>
            collapsed ? (
              <RailGroup key={g.id} last={gi === navGroups.length - 1}>
                {g.items.map((d) => (
                  <RailLink key={d.to} {...d} />
                ))}
              </RailGroup>
            ) : (
              <SidebarGroup
                key={g.id}
                group={g}
                open={!closedGroups.includes(g.id)}
                onToggle={() => toggleGroup(g.id)}
              />
            ),
          )}
        </nav>

        <div className="shrink-0 border-t border-[#ececef] dark:border-ink-800 w-full">
          <div className={collapsed ? 'flex justify-center pt-2' : 'px-2.5 pt-2'}>
            <button
              type="button"
              onClick={() => setSidebar(!collapsed)}
              aria-label={collapsed ? t('expandSidebar') : t('collapseSidebar')}
              title={collapsed ? t('expandSidebar') : t('collapseSidebar')}
              className={`h-8 rounded-[10px] flex items-center gap-2.5 text-[13px] text-ink-500 dark:text-ink-400 hover:bg-ink-100 hover:text-ink-900 dark:hover:bg-ink-800 dark:hover:text-ink-50 transition-colors ${FOCUS_RING} ${
                collapsed ? 'w-9 justify-center' : 'w-full px-2.5'
              }`}
            >
              {collapsed ? (
                <PanelLeftOpen size={16} strokeWidth={1.75} aria-hidden />
              ) : (
                <>
                  <PanelLeftClose size={16} strokeWidth={1.75} aria-hidden />
                  <span>{t('collapse')}</span>
                </>
              )}
            </button>
          </div>

          {/* User menu — bottom anchor */}
          <div
            className={`relative py-2 ${collapsed ? 'flex justify-center' : 'px-2.5'}`}
          >
            <button
              type="button"
              onClick={() => setUserMenuOpen((v) => !v)}
              ref={userBtnRef}
              className={`h-9 rounded-[10px] flex items-center gap-2.5 hover:bg-ink-100 dark:hover:bg-ink-800 transition-colors ${FOCUS_RING} ${
                collapsed ? 'w-9 justify-center' : 'w-full px-1.5 text-left'
              }`}
              title={user?.email ?? t('userMenu.label')}
              aria-label={t('userMenu.trigger')}
              aria-haspopup="true"
              aria-expanded={userMenuOpen}
            >
              <span className="h-7 w-7 shrink-0 rounded-full bg-accent-600 text-white text-xs font-semibold flex items-center justify-center">
                {(user?.display_name ?? user?.email ?? '?').slice(0, 1).toUpperCase()}
              </span>
              {!collapsed && (
                <span className="min-w-0 flex-1 truncate text-[13px] text-ink-700 dark:text-ink-200">
                  {user?.display_name ?? user?.email ?? t('userMenu.label')}
                </span>
              )}
            </button>

            {userMenuOpen && (
              <UserMenu
                user={user}
                onClose={closeUserMenu}
                onLogout={logout}
              />
            )}
          </div>
        </div>
      </aside>

      {/* ─── Main column ─────────────────────────────────────────── */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Slim top bar */}
        <header className="h-14 flex items-center justify-between px-6 border-b border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 shrink-0">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            aria-label={t('openNavigation')}
            className={`md:hidden -ml-2 mr-2 h-9 w-9 rounded-[10px] flex items-center justify-center text-ink-600 dark:text-ink-300 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
          >
            <Menu size={18} aria-hidden />
          </button>
          <div className="md:hidden flex items-center gap-2 text-ink-900 dark:text-ink-50 font-semibold mr-auto">
            <span
              aria-hidden
              className="block h-6 w-6 rounded-[7px]"
              style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
            />
            {APP_NAME}
          </div>
          <div className="hidden md:block" />

          <div className="flex items-center gap-2">
            <WorkspaceSwitcher activeWsId={activeWsId} />
            <button
              type="button"
              className="hidden md:inline-flex items-center gap-2 rounded-lg border border-[#ececef] dark:border-ink-800
                         bg-white dark:bg-ink-900 px-2.5 py-1.5 text-xs text-ink-600 dark:text-ink-400
                         hover:bg-ink-50 dark:hover:bg-ink-800 hover:text-ink-900 dark:hover:text-ink-50
                         transition-colors"
              title={t('openCommandPalette')}
              onClick={() => {
                window.dispatchEvent(
                  new KeyboardEvent('keydown', { key: 'k', metaKey: true }),
                );
              }}
            >
              <Search size={14} aria-hidden />
              <span>{t('search')}</span>
              <span className="kbd ml-2">⌘K</span>
            </button>
          </div>
        </header>

        <main
          id="main-content"
          ref={mainRef}
          tabIndex={-1}
          className="flex-1 overflow-y-auto px-4 py-5 sm:px-6 sm:py-6 focus:outline-none"
        >
          <div className="mx-auto w-full max-w-[1280px]">
            {/* Lazy pages load here, so the shell stays put while a chunk arrives. */}
            <Suspense fallback={<FullPageLoader />}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>

      {drawerOpen && (
        <MobileDrawer groups={navGroups} onClose={closeDrawer} />
      )}

      <CommandPalette wsId={activeWsId} />
      <AIAdvisorWidget />
    </div>
  );
}

// ─── Destinations ─────────────────────────────────────────────────

interface Destination {
  to: string;
  exact?: boolean;
  /** Path prefix that must not count as active (a sibling owns it). */
  excludePrefix?: string;
  icon: LucideIcon;
  label: string;
}

interface NavGroup {
  id: string;
  title: string;
  items: Destination[];
}

/** Single source of truth for the sidebar, the icon rail and the mobile drawer. */
function buildNavGroups(
  t: TFunction<'nav'>,
  ws: string | undefined,
  isSuperuser: boolean,
): NavGroup[] {
  const groups: NavGroup[] = [];
  if (!ws) {
    groups.push({
      id: 'build',
      title: t('groups.build'),
      items: [{ to: '/', exact: true, icon: House, label: t('items.workspaces') }],
    });
  } else {
    const w = `/workspaces/${ws}`;
    groups.push({
      id: 'build',
      title: t('groups.build'),
      items: [
        { to: `${w}/home`, icon: LayoutDashboard, label: t('items.dashboard') },
        { to: w, exact: true, icon: Folder, label: t('items.projects') },
        { to: `${w}/datasets`, icon: Database, label: t('items.datasets') },
        { to: `${w}/use-cases`, icon: Lightbulb, label: t('items.useCases') },
      ],
    });
    // Models: registry -> deployment -> post-deploy ops.
    groups.push({
      id: 'models',
      title: t('groups.models'),
      items: [
        { to: `${w}/models`, icon: Boxes, label: t('items.modelRegistry') },
        { to: `${w}/deployments`, icon: Rocket, label: t('items.deployments') },
        { to: `${w}/monitoring`, icon: Activity, label: t('items.monitoring') },
        { to: `${w}/drift`, icon: TrendingUp, label: t('items.drift') },
      ],
    });
    // Automation: recurring jobs, gates, notifications, recipes, provenance.
    groups.push({
      id: 'automation',
      title: t('groups.automation'),
      items: [
        { to: `${w}/schedules`, icon: Clock, label: t('items.schedules') },
        { to: `${w}/templates`, icon: LayoutTemplate, label: t('items.templates') },
        { to: `${w}/webhooks`, icon: Webhook, label: t('items.webhooks') },
        { to: `${w}/approvals`, icon: CircleCheck, label: t('items.approvals') },
        { to: `${w}/lineage`, icon: Network, label: t('items.lineage') },
        { to: `${w}/git`, icon: GitBranch, label: t('items.git') },
      ],
    });
  }
  const workspace: Destination[] = ws
    ? [
        { to: `/workspaces/${ws}/members`, icon: Users, label: t('items.members') },
        { to: `/workspaces/${ws}/billing`, icon: Gauge, label: t('items.usagePlan') },
        { to: `/workspaces/${ws}/connections`, icon: Plug, label: t('items.connections') },
        { to: `/workspaces/${ws}/secrets`, icon: KeyRound, label: t('items.secrets') },
        { to: `/workspaces/${ws}/llm`, icon: Sparkles, label: t('items.llmSettings') },
        {
          to: `/workspaces/${ws}/admin/integrations`,
          icon: Puzzle,
          label: t('items.integrations'),
        },
        {
          to: `/workspaces/${ws}/admin`,
          excludePrefix: `/workspaces/${ws}/admin/integrations`,
          icon: Settings,
          label: t('items.settings'),
        },
      ]
    : [];
  workspace.push({ to: '/account/api-keys', icon: Key, label: t('items.apiKeys') });
  groups.push({ id: 'workspace', title: t('groups.workspace'), items: workspace });
  if (isSuperuser) {
    groups.push({
      id: 'admin',
      title: t('groups.admin'),
      items: [
        { to: '/admin/users', icon: UserCog, label: t('items.platformUsers') },
        { to: '/admin/audit', icon: ScrollText, label: t('items.auditLog') },
        { to: '/admin/queues', icon: Layers, label: t('items.queues') },
      ],
    });
  }
  return groups;
}

// ─── Sidebar state hooks ──────────────────────────────────────────

const GROUPS_KEY = 'pycaret-nav-closed-groups';

function readClosedGroups(): string[] {
  try {
    const raw = localStorage.getItem(GROUPS_KEY);
    const v: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

/** Collapsed nav group ids, remembered in localStorage. */
function useClosedGroups(): [string[], (id: string) => void] {
  const [closed, setClosed] = useState<string[]>(readClosedGroups);
  const toggle = useCallback((id: string) => {
    setClosed((prev) => {
      const next = prev.includes(id) ? prev.filter((g) => g !== id) : [...prev, id];
      try {
        localStorage.setItem(GROUPS_KEY, JSON.stringify(next));
      } catch {
        /* storage unavailable: state still works for this session */
      }
      return next;
    });
  }, []);
  return [closed, toggle];
}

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

// ─── Route-change focus ───────────────────────────────────────────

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

// ─── Workspace switcher ───────────────────────────────────────────

function WorkspaceSwitcher({ activeWsId }: { activeWsId: string | undefined }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const nav = useNavigate();
  const { t } = useTranslation('nav');

  const list = useQuery({
    queryKey: ['workspaces'],
    queryFn: workspacesApi.list,
    staleTime: 30_000,
  });

  // Close on outside click + Escape.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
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

  const active = list.data?.find((w) => w.id === activeWsId);
  const label = active?.name ?? t('workspaceSwitcher.placeholder');

  return (
    <div ref={ref} className="relative">
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-2 rounded-lg border border-[#ececef] dark:border-ink-800
                   bg-white dark:bg-ink-900 px-3 py-1.5 text-sm font-medium
                   text-ink-800 dark:text-ink-100
                   hover:bg-ink-50 dark:hover:bg-ink-800
                   transition-colors max-w-[200px]"
      >
        <span
          aria-hidden
          className="h-5 w-5 rounded bg-accent-50 dark:bg-accent-500/15 text-accent-600 dark:text-accent-400 flex items-center justify-center shrink-0"
        >
          <House size={13} />
        </span>
        <span className="truncate">{label}</span>
        <ChevronDown size={14} aria-hidden />
      </button>

      {open && (
        <div id={menuId} className="absolute right-0 top-full mt-1.5 w-72 z-50 rounded-xl border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 shadow-soft-3 py-1.5 text-sm">
          <div className="px-3 pb-1.5 pt-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
            {t('workspaceSwitcher.heading')}
          </div>
          <ul className="max-h-72 overflow-y-auto">
            {list.isLoading && (
              <li className="px-3 py-2 text-ink-500 text-xs">{t('states.loading', { ns: 'common' })}</li>
            )}
            {list.data && list.data.length === 0 && (
              <li className="px-3 py-2 text-ink-500 text-xs">{t('workspaceSwitcher.empty')}</li>
            )}
            {list.data?.map((w) => {
              const isActive = w.id === activeWsId;
              return (
                <li key={w.id}>
                  <button
                    type="button"
                    aria-current={isActive ? 'true' : undefined}
                    onClick={() => {
                      setOpen(false);
                      nav(`/workspaces/${w.id}`);
                    }}
                    className={`w-full text-left flex items-center gap-2.5 px-3 py-2 transition-colors ${
                      isActive
                        ? 'bg-ink-100 dark:bg-ink-800 text-ink-900 dark:text-ink-50'
                        : 'text-ink-700 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800'
                    }`}
                  >
                    <span
                      aria-hidden
                      className={`h-5 w-5 rounded flex items-center justify-center shrink-0 ${
                        isActive
                          ? 'bg-accent-600 text-white'
                          : 'bg-ink-100 dark:bg-ink-800 text-ink-500'
                      }`}
                    >
                      <House size={13} />
                    </span>
                    <span className="truncate flex-1">{w.name}</span>
                    {isActive && (
                      <span className="text-accent-600 dark:text-accent-400 shrink-0">
                        <Check size={14} aria-hidden />
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="border-t border-ink-100 dark:border-ink-800 mt-1 pt-1">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                nav('/');
              }}
              className="w-full text-left flex items-center gap-2.5 px-3 py-2 text-ink-700 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800 transition-colors"
            >
              <span className="text-ink-500">
                <LayoutGrid size={14} aria-hidden />
              </span>
              <span>{t('workspaceSwitcher.manageAll')}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

// ─── User menu popover ────────────────────────────────────────────

const LEGAL_LINKS = [
  { to: '/legal/terms', key: 'terms' },
  { to: '/legal/privacy', key: 'privacy' },
  { to: '/legal/cookies', key: 'cookies' },
] as const;

function UserMenu({
  user,
  onClose,
  onLogout,
}: {
  user: { email?: string; display_name?: string | null } | null | undefined;
  /** `restoreFocus` is true only for keyboard dismissal (Escape). */
  onClose: (restoreFocus: boolean) => void;
  onLogout: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { t } = useTranslation('nav');

  // Close on outside click.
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
      className="absolute bottom-2 left-full ml-2 w-60 z-50 rounded-xl border border-[#ececef] dark:border-ink-800
                 bg-white dark:bg-ink-900 shadow-soft-3 py-1 text-sm"
    >
      {user?.email && (
        <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800">
          <div className="font-medium text-ink-800 dark:text-ink-100 truncate">
            {user.display_name ?? user.email}
          </div>
          <div className="text-xs text-ink-500 truncate">{user.email}</div>
        </div>
      )}

      <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800 space-y-2">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1.5">
            {t('theme.label', { ns: 'common' })}
          </div>
          <ThemePicker />
        </div>
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1.5">
            {t('language.label', { ns: 'common' })}
          </div>
          <LanguagePicker />
        </div>
      </div>

      <Link
        to="/account"
        onClick={() => onClose(false)}
        className="w-full flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300
                   hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <UserCog size={14} aria-hidden />
        {t('userMenu.account')}
      </Link>

      <button
        type="button"
        onClick={onLogout}
        className="w-full text-left flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300
                   hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <LogOut size={14} aria-hidden />
        {t('userMenu.signOut')}
      </button>

      <a
        href={SITE_URL}
        onClick={() => onClose(false)}
        className="w-full flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300
                   hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <Globe size={14} aria-hidden />
        {t('app.visitSite', { ns: 'common', site: SITE_HOST })}
      </a>

      <div className="border-t border-ink-100 dark:border-ink-800 px-3 py-2 flex items-center gap-3 text-xs text-ink-500">
        {LEGAL_LINKS.map((l) => (
          <Link
            key={l.to}
            to={l.to}
            onClick={() => onClose(false)}
            className="hover:text-ink-900 dark:hover:text-ink-50 transition-colors"
          >
            {t(`legal.${l.key}`, { ns: 'common' })}
          </Link>
        ))}
      </div>
    </div>
  );
}

// ─── Sidebar primitives ────────────────────────────────────────────

/**
 * NavLink that honours `excludePrefix`: when the current path is inside the
 * excluded prefix the link is neither styled nor announced as current
 * (NavLink alone would still set aria-current).
 */
function DestLink({
  d,
  className,
  children,
  ...rest
}: {
  d: { to: string; exact?: boolean; excludePrefix?: string };
  className: (state: { isActive: boolean }) => string;
  children: ReactNode;
  title?: string;
  'aria-label'?: string;
}) {
  const { pathname } = useLocation();
  if (d.excludePrefix && pathname.startsWith(d.excludePrefix)) {
    return (
      <Link to={d.to} className={className({ isActive: false })} {...rest}>
        {children}
      </Link>
    );
  }
  return (
    <NavLink to={d.to} end={d.exact} className={className} {...rest}>
      {children}
    </NavLink>
  );
}

const NAV_ITEM_CLASS = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-2.5 rounded-[10px] px-2.5 py-[7px] text-[13.5px] font-medium transition-colors ${FOCUS_RING} ${
    isActive
      ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-400'
      : 'text-ink-600 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50'
  }`;

function SidebarGroup({
  group,
  open,
  onToggle,
}: {
  group: NavGroup;
  open: boolean;
  onToggle: () => void;
}) {
  const panelId = `nav-group-${group.id}`;
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls={panelId}
        className={`w-full flex items-center justify-between rounded-md px-2.5 pt-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400 hover:text-ink-600 dark:hover:text-ink-200 ${FOCUS_RING}`}
      >
        <span>{group.title}</span>
        <Chevron size={12} aria-hidden />
      </button>
      {open && (
        <ul id={panelId} className="space-y-0.5">
          {group.items.map((d) => (
            <li key={d.to}>
              <DestLink d={d} className={NAV_ITEM_CLASS}>
                <d.icon size={17} strokeWidth={1.75} aria-hidden className="shrink-0" />
                <span className="truncate" title={d.label}>{d.label}</span>
              </DestLink>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ─── Rail primitives ───────────────────────────────────────────────

function RailGroup({ children, last = false }: { children: ReactNode; last?: boolean }) {
  return (
    <div
      className={`flex flex-col items-center gap-1.5 w-full ${
        last ? '' : 'pb-1.5 border-b border-ink-100 dark:border-ink-800/70'
      }`}
    >
      {children}
    </div>
  );
}

function RailLink({
  to,
  exact = false,
  excludePrefix,
  icon: Icon,
  label,
}: {
  to: string;
  exact?: boolean;
  excludePrefix?: string;
  icon: LucideIcon;
  label: string;
}) {
  return (
    <DestLink
      d={{ to, exact, excludePrefix }}
      title={label}
      aria-label={label}
      className={({ isActive }) => {
        return `h-9 w-9 shrink-0 rounded-[10px] flex items-center justify-center transition-colors ${FOCUS_RING} ${
          isActive
            ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-400'
            : 'text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50'
        }`;
      }}
    >
      <Icon size={18} strokeWidth={1.75} aria-hidden />
    </DestLink>
  );
}

// ─── Mobile drawer ─────────────────────────────────────────────────

function MobileDrawer({
  groups,
  onClose,
}: {
  groups: NavGroup[];
  onClose: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const location = useLocation();
  const { t } = useTranslation('nav');
  const first = useRef(true);

  // Close after navigation (skip the initial mount).
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname]);

  // Escape closes, Tab is trapped, focus moves in on open and returns on close.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    panelRef.current?.querySelector<HTMLElement>('a, button')?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !panelRef.current) return;
      const f = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>('a[href], button'),
      );
      if (f.length === 0) return;
      const firstEl = f[0]!;
      const lastEl = f[f.length - 1]!;
      if (e.shiftKey && document.activeElement === firstEl) {
        e.preventDefault();
        lastEl.focus();
      } else if (!e.shiftKey && document.activeElement === lastEl) {
        e.preventDefault();
        firstEl.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      opener?.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="md:hidden fixed inset-0 z-50" data-testid="mobile-drawer">
      <div
        className="absolute inset-0 bg-ink-950/40"
        onClick={onClose}
        aria-hidden
        data-testid="drawer-backdrop"
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={t('drawerLabel')}
        className="absolute inset-y-0 left-0 w-64 max-w-[85vw] flex flex-col bg-white dark:bg-ink-900 border-r border-[#ececef] dark:border-ink-800 shadow-soft-3"
      >
        <div className="flex h-14 items-center justify-between px-4 border-b border-[#ececef] dark:border-ink-800 shrink-0">
          <span className="font-semibold text-ink-900 dark:text-ink-50">{APP_NAME}</span>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('closeNavigation')}
            className={`h-9 w-9 rounded-[10px] flex items-center justify-center text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        <nav aria-label={t('mobileLabel')} className="flex-1 overflow-y-auto p-2">
          {groups.map((g) => (
            <div key={g.id}>
              <div className="px-3 pt-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
                {g.title}
              </div>
              <div className="space-y-0.5">
                {g.items.map((d) => (
                  <DestLink key={d.to} d={d} className={NAV_ITEM_CLASS}>
                    <d.icon size={18} strokeWidth={1.75} aria-hidden />
                    <span className="truncate" title={d.label}>{d.label}</span>
                  </DestLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
      </div>
    </div>
  );
}
