import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import {
  authApi,
  deploymentsApi,
  runsApi,
  workspacesApi,
} from '@/api/endpoints';
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  Boxes,
  Check,
  ChevronDown,
  CircleCheck,
  Clock,
  Database,
  Folder,
  GitBranch,
  House,
  Key,
  KeyRound,
  Layers,
  Menu,
  LayoutDashboard,
  LayoutGrid,
  LayoutTemplate,
  LogOut,
  Monitor,
  Moon,
  Network,
  Plug,
  Rocket,
  ScrollText,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
  TrendingUp,
  UserCog,
  Users,
  Webhook,
  X,
  type LucideIcon,
} from 'lucide-react';
import { CommandPalette } from '@/components/CommandPalette';
import { AIAdvisorWidget } from '@/components/AIAdvisorWidget';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { useUIPrefs, type Theme } from '@/state/uiPrefs';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-ink-900';

/**
 * Authenticated app shell — slim 56px icon rail + content pane.
 *
 * Every destination is an icon with its label as a tooltip (and aria-label);
 * groups are separated by hairlines. Light/dark/system theme picker and the
 * legal links live in the user menu at the bottom of the rail.
 */
export function Layout() {
  const nav = useNavigate();
  const location = useLocation();
  const clear = useAuthStore((s) => s.clear);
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

  const logout = async () => {
    try {
      await authApi.logout();
    } finally {
      clear();
      nav('/login', { replace: true });
    }
  };

  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const userBtnRef = useRef<HTMLButtonElement>(null);
  const closeUserMenu = useCallback((restoreFocus: boolean) => {
    setUserMenuOpen(false);
    if (restoreFocus) userBtnRef.current?.focus();
  }, []);
  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  const navGroups = buildNavGroups(activeWsId, !!user?.is_superuser);

  return (
    <div className="min-h-screen flex bg-[#f7f7f8] dark:bg-ink-950">
      {/* ─── Icon rail ───────────────────────────────────────────── */}
      {/* h-screen sticky top-0 keeps the rail exactly viewport-high so the
          bottom-pinned user menu never scrolls away with long pages. */}
      <aside className="hidden md:flex md:h-screen md:sticky md:top-0 w-14 shrink-0 flex-col items-center border-r border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900">
        <Link
          to="/"
          title="PyCaret home"
          aria-label="PyCaret home"
          className="mt-3.5 mb-3 shrink-0"
        >
          <span
            aria-hidden
            className="block h-[30px] w-[30px] rounded-[9px]"
            style={{ background: 'linear-gradient(135deg, #2563eb, #06b6d4)' }}
          />
        </Link>

        <nav
          aria-label="Main"
          className="flex-1 min-h-0 w-full overflow-y-auto scrollbar-hover-only flex flex-col items-center gap-1.5 pb-3"
        >
          {navGroups.map((g, gi) => (
            <RailGroup key={gi} last={gi === navGroups.length - 1}>
              {g.map((d) => (
                <RailLink key={d.to} {...d} />
              ))}
            </RailGroup>
          ))}
        </nav>

        {/* User menu — bottom anchor */}
        <div className="relative w-full flex justify-center border-t border-[#ececef] dark:border-ink-800 py-2.5 shrink-0">
          <button
            type="button"
            onClick={() => setUserMenuOpen((v) => !v)}
            ref={userBtnRef}
            className={`h-9 w-9 rounded-[10px] flex items-center justify-center hover:bg-ink-100 dark:hover:bg-ink-800 transition-colors ${FOCUS_RING}`}
            title={user?.email ?? 'Account'}
            aria-label="Account menu"
            aria-haspopup="true"
            aria-expanded={userMenuOpen}
          >
            <span className="h-7 w-7 rounded-full bg-accent-600 text-white text-xs font-semibold flex items-center justify-center">
              {(user?.display_name ?? user?.email ?? '?').slice(0, 1).toUpperCase()}
            </span>
          </button>

          {userMenuOpen && (
            <UserMenu
              user={user}
              onClose={closeUserMenu}
              onLogout={logout}
            />
          )}
        </div>
      </aside>

      {/* ─── Main column ─────────────────────────────────────────── */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Slim top bar */}
        <header className="h-14 flex items-center justify-between px-6 border-b border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 shrink-0">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            aria-label="Open navigation"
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
            PyCaret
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
              title="Open command palette"
              onClick={() => {
                window.dispatchEvent(
                  new KeyboardEvent('keydown', { key: 'k', metaKey: true }),
                );
              }}
            >
              <Search size={14} aria-hidden />
              <span>Search</span>
              <span className="kbd ml-2">⌘K</span>
            </button>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto px-6 py-8">
          <div className="mx-auto w-full max-w-6xl">
            <Outlet />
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
  icon: LucideIcon;
  label: string;
}

/** Single source of truth for the rail and the mobile drawer. */
function buildNavGroups(
  ws: string | undefined,
  isSuperuser: boolean,
): Destination[][] {
  const groups: Destination[][] = [];
  if (!ws) {
    groups.push([{ to: '/', exact: true, icon: House, label: 'Workspaces' }]);
  } else {
    const w = `/workspaces/${ws}`;
    groups.push([
      { to: `${w}/home`, icon: LayoutDashboard, label: 'Dashboard' },
      { to: w, exact: true, icon: Folder, label: 'Projects' },
      { to: `${w}/datasets`, icon: Database, label: 'Datasets' },
    ]);
    // Models: registry -> deployment -> post-deploy ops.
    groups.push([
      { to: `${w}/models`, icon: Boxes, label: 'Model registry' },
      { to: `${w}/deployments`, icon: Rocket, label: 'Deployments' },
      { to: `${w}/monitoring`, icon: Activity, label: 'Monitoring' },
      { to: `${w}/drift`, icon: TrendingUp, label: 'Drift' },
      { to: `${w}/lineage`, icon: Network, label: 'Lineage' },
    ]);
    // Automation: recurring jobs, gates, notifications, recipes.
    groups.push([
      { to: `${w}/approvals`, icon: CircleCheck, label: 'Approvals' },
      { to: `${w}/schedules`, icon: Clock, label: 'Schedules' },
      { to: `${w}/templates`, icon: LayoutTemplate, label: 'Templates' },
      { to: `${w}/webhooks`, icon: Webhook, label: 'Webhooks' },
    ]);
    // Settings: workspace configuration.
    groups.push([
      { to: `${w}/connections`, icon: Plug, label: 'Connections' },
      { to: `${w}/secrets`, icon: KeyRound, label: 'Secrets' },
      { to: `${w}/git`, icon: GitBranch, label: 'Git' },
      { to: `${w}/llm`, icon: Sparkles, label: 'LLM' },
      { to: `${w}/members`, icon: Users, label: 'Members' },
      { to: `${w}/admin`, icon: ShieldCheck, label: 'Admin' },
    ]);
  }
  const account: Destination[] = [
    { to: '/account/api-keys', icon: Key, label: 'API keys' },
  ];
  if (isSuperuser) {
    account.push(
      { to: '/admin/users', icon: UserCog, label: 'Platform users' },
      { to: '/admin/audit', icon: ScrollText, label: 'Audit log' },
      { to: '/admin/queues', icon: Layers, label: 'Queues & workers' },
    );
  }
  groups.push(account);
  return groups;
}

// ─── Workspace switcher ───────────────────────────────────────────

function WorkspaceSwitcher({ activeWsId }: { activeWsId: string | undefined }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const nav = useNavigate();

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
      if (e.key === 'Escape') setOpen(false);
    };
    setTimeout(() => document.addEventListener('click', onDoc), 0);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('click', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const active = list.data?.find((w) => w.id === activeWsId);
  const label = active?.name ?? 'Pick a workspace';

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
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
        <div className="absolute right-0 top-full mt-1.5 w-72 z-50 rounded-xl border border-[#ececef] dark:border-ink-800 bg-white dark:bg-ink-900 shadow-soft-3 py-1.5 text-sm">
          <div className="px-3 pb-1.5 pt-1 text-[11px] font-semibold uppercase tracking-wider text-ink-400">
            Workspaces
          </div>
          <ul className="max-h-72 overflow-y-auto">
            {list.isLoading && (
              <li className="px-3 py-2 text-ink-500 text-xs">Loading…</li>
            )}
            {list.data && list.data.length === 0 && (
              <li className="px-3 py-2 text-ink-500 text-xs">No workspaces yet.</li>
            )}
            {list.data?.map((w) => {
              const isActive = w.id === activeWsId;
              return (
                <li key={w.id}>
                  <button
                    type="button"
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
              <span>Manage all workspaces</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

// ─── User menu popover ────────────────────────────────────────────

const THEME_OPTIONS: { value: Theme; label: ReactNode; title: string; ariaLabel: string }[] = [
  { value: 'light', label: <Sun size={14} aria-hidden className="mx-auto" />, title: 'Light', ariaLabel: 'Light' },
  { value: 'dark', label: <Moon size={14} aria-hidden className="mx-auto" />, title: 'Dark', ariaLabel: 'Dark' },
  {
    value: 'system',
    label: <Monitor size={14} aria-hidden className="mx-auto" />,
    title: 'System',
    ariaLabel: 'System',
  },
];

const LEGAL_LINKS = [
  { to: '/legal/terms', label: 'Terms' },
  { to: '/legal/privacy', label: 'Privacy' },
  { to: '/legal/cookies', label: 'Cookies' },
];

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
  const theme = useUIPrefs((s) => s.theme);
  const setTheme = useUIPrefs((s) => s.setTheme);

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
      aria-label="Account"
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

      {/* Theme picker */}
      <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-400 mb-1.5">
          Theme
        </div>
        <SegmentedControl<Theme>
          aria-label="Theme"
          options={THEME_OPTIONS}
          value={theme}
          onChange={setTheme}
        />
      </div>

      <Link
        to="/account"
        onClick={() => onClose(false)}
        className="w-full flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300
                   hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <UserCog size={14} aria-hidden />
        Account
      </Link>

      <button
        type="button"
        onClick={onLogout}
        className="w-full text-left flex items-center gap-2 px-3 py-2 text-ink-700 dark:text-ink-300
                   hover:bg-ink-50 dark:hover:bg-ink-800"
      >
        <LogOut size={14} aria-hidden />
        Sign out
      </button>

      <div className="border-t border-ink-100 dark:border-ink-800 px-3 py-2 flex items-center gap-3 text-xs text-ink-500">
        {LEGAL_LINKS.map((l) => (
          <Link
            key={l.to}
            to={l.to}
            onClick={() => onClose(false)}
            className="hover:text-ink-900 dark:hover:text-ink-50 transition-colors"
          >
            {l.label}
          </Link>
        ))}
      </div>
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
  icon: Icon,
  label,
}: {
  to: string;
  exact?: boolean;
  icon: LucideIcon;
  label: string;
}) {
  return (
    <NavLink
      to={to}
      end={exact}
      title={label}
      aria-label={label}
      className={({ isActive }) =>
        `h-9 w-9 shrink-0 rounded-[10px] flex items-center justify-center transition-colors ${FOCUS_RING} ${
          isActive
            ? 'bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400'
            : 'text-ink-500 hover:bg-ink-100 hover:text-ink-900 dark:text-ink-400 dark:hover:bg-ink-800 dark:hover:text-ink-50'
        }`
      }
    >
      <Icon size={18} strokeWidth={1.75} aria-hidden />
    </NavLink>
  );
}

// ─── Mobile drawer ─────────────────────────────────────────────────

function MobileDrawer({
  groups,
  onClose,
}: {
  groups: Destination[][];
  onClose: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const location = useLocation();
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
        aria-label="Navigation"
        className="absolute inset-y-0 left-0 w-64 max-w-[85vw] flex flex-col bg-white dark:bg-ink-900 border-r border-[#ececef] dark:border-ink-800 shadow-soft-3"
      >
        <div className="flex h-14 items-center justify-between px-4 border-b border-[#ececef] dark:border-ink-800 shrink-0">
          <span className="font-semibold text-ink-900 dark:text-ink-50">PyCaret</span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className={`h-9 w-9 rounded-[10px] flex items-center justify-center text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800 ${FOCUS_RING}`}
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        <nav aria-label="Mobile" className="flex-1 overflow-y-auto p-2 space-y-2">
          {groups.map((g, gi) => (
            <div
              key={gi}
              className={`space-y-0.5 ${
                gi < groups.length - 1
                  ? 'pb-2 border-b border-ink-100 dark:border-ink-800/70'
                  : ''
              }`}
            >
              {g.map((d) => (
                <NavLink
                  key={d.to}
                  to={d.to}
                  end={d.exact}
                  className={({ isActive }) =>
                    `flex items-center gap-3 rounded-[10px] px-3 py-2 text-sm font-medium transition-colors ${FOCUS_RING} ${
                      isActive
                        ? 'bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400'
                        : 'text-ink-600 hover:bg-ink-100 dark:text-ink-400 dark:hover:bg-ink-800'
                    }`
                  }
                >
                  <d.icon size={18} strokeWidth={1.75} aria-hidden />
                  <span className="truncate">{d.label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </div>
    </div>
  );
}
