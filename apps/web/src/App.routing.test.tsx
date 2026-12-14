/**
 * App-level behaviour: the real <App> route tree and gates, with the heavy
 * shell and a couple of pages stubbed. Covers first-run routing, signed-out
 * redirects with return URL, guest-only pages, session expiry, sign-out,
 * cross-tab sign-out, sign-up disabled, 404 and the error boundary.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { redirectTo } from '@/legal/redirect';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios, { AxiosError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import App from '@/App';
import { api } from '@/api/client';
import { REFRESH_KEY, useAuthStore } from '@/state/auth';
import { signOut } from '@/state/session';
import { TITLE_BRAND } from '@/config';

const mocks = vi.hoisted(() => ({
  status: vi.fn(),
  config: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  protectedRenders: vi.fn(),
  runResultsEffect: vi.fn(),
  crash: false,
}));

vi.mock('@/legal/redirect', () => ({ redirectTo: vi.fn() }));
vi.mock('@/api/endpoints', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/endpoints')>()),
  setupApi: { status: mocks.status, bootstrap: vi.fn() },
  authApi: {
    config: mocks.config,
    login: mocks.login,
    logout: mocks.logout,
    signup: vi.fn(),
    forgotPassword: vi.fn(),
    me: vi.fn().mockResolvedValue({ id: 'u1', email: 'a@b.co' }),
  },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));
vi.mock('react-plotly.js', () => ({ default: () => null }));
// The shell itself is covered by Layout tests; here it only has to mark
// "a protected page shell rendered".
vi.mock('@/components/Layout', async () => {
  const { Outlet } = await import('react-router-dom');
  return {
    Layout: () => {
      mocks.protectedRenders();
      return (
        <div data-testid="shell">
          <Outlet />
        </div>
      );
    },
  };
});
vi.mock('@/pages/Workspaces', async () => {
  const { useNavigate } = await import('react-router-dom');
  return {
    Workspaces: () => {
      const nav = useNavigate();
      return (
        <>
          <p>HOME PAGE</p>
          <button type="button" onClick={() => nav(-1)}>
            BROWSER BACK
          </button>
        </>
      );
    },
  };
});
vi.mock('@/pages/RunDetail', async () => {
  const { useLocation } = await import('react-router-dom');
  const { useEffect } = await import('react');
  return {
    RunDetail: () => {
      const loc = useLocation();
      useEffect(() => {
        mocks.runResultsEffect();
      }, []);
      if (mocks.crash) throw new Error('kaboom');
      return <p>RUN RESULTS at {`${loc.pathname}${loc.search}${loc.hash}`}</p>;
    },
  };
});

vi.mock('@/pages/WorkspaceDetail', () => ({ WorkspaceDetail: () => <p>PAGE WorkspaceDetail</p> }));
vi.mock('@/pages/home/WorkspaceHome', () => ({ WorkspaceHome: () => <p>PAGE WorkspaceHome</p> }));
// INT22b: the former placeholder areas are real pages now.
vi.mock('@/pages/ScheduledReports', () => ({ ScheduledReports: () => <p>PAGE ScheduledReports</p> }));
vi.mock('@/pages/SemanticModels', () => ({ SemanticModels: () => <p>PAGE SemanticModels</p> }));
vi.mock('@/pages/Dashboards', () => ({ Dashboards: () => <p>PAGE Dashboards</p> }));
vi.mock('@/pages/Queries', () => ({ Queries: () => <p>PAGE Queries</p> }));
vi.mock('@/pages/Agents', () => ({ Agents: () => <p>PAGE Agents</p> }));
vi.mock('@/pages/Knowledge', () => ({ Knowledge: () => <p>PAGE Knowledge</p> }));
vi.mock('@/pages/MetricDefinitions', () => ({ MetricDefinitions: () => <p>PAGE MetricDefinitions</p> }));
vi.mock('@/components/ModelBreadthPanel', () => ({ ModelBreadthPanel: () => <p>PAGE ModelBreadth</p> }));
vi.mock('@/pages/ProjectRuns', () => ({ ProjectRuns: () => <p>PAGE ProjectRuns</p> }));
vi.mock('@/pages/RegisteredModels', () => ({ RegisteredModels: () => <p>PAGE RegisteredModels</p> }));
vi.mock('@/pages/Deployments', () => ({ Deployments: () => <p>PAGE Deployments</p> }));
vi.mock('@/pages/AdminWorkspace', () => ({ AdminWorkspace: () => <p>PAGE AdminWorkspace</p> }));
vi.mock('@/pages/WorkspaceMembers', () => ({ WorkspaceMembers: () => <p>PAGE WorkspaceMembers</p> }));
vi.mock('@/pages/UsagePlan', () => ({ UsagePlan: () => <p>PAGE UsagePlan</p> }));
vi.mock('@/pages/Connections', () => ({ Connections: () => <p>PAGE Connections</p> }));
vi.mock('@/pages/Secrets', () => ({ Secrets: () => <p>PAGE Secrets</p> }));
vi.mock('@/pages/LLMSettings', () => ({ LLMSettings: () => <p>PAGE LLMSettings</p> }));
vi.mock('@/pages/AdminIntegrations', () => ({ AdminIntegrations: () => <p>PAGE AdminIntegrations</p> }));
vi.mock('@/pages/Webhooks', () => ({ Webhooks: () => <p>PAGE Webhooks</p> }));
vi.mock('@/pages/GitRepositories', () => ({ GitRepositories: () => <p>PAGE GitRepositories</p> }));
vi.mock('@/pages/Schedules', () => ({ Schedules: () => <p>PAGE Schedules</p> }));
vi.mock('@/pages/ExperimentTemplates', () => ({ ExperimentTemplates: () => <p>PAGE ExperimentTemplates</p> }));
vi.mock('@/pages/WorkspaceAuditLogs', () => ({ WorkspaceAuditLogs: () => <p>PAGE WorkspaceAuditLogs</p> }));
vi.mock('@/pages/AdminUsers', () => ({ AdminUsers: () => <p>PAGE AdminUsers</p> }));
vi.mock('@/pages/AccountSettings', () => ({ AccountSettings: () => <p>PAGE AccountSettings</p> }));

const pair = (a: string, r: string) => ({
  access_token: a,
  refresh_token: r,
  token_type: 'bearer' as const,
  expires_in: 3600,
});
const http = (status: number) => Object.assign(new Error(`http ${status}`), { response: { status } });
const originalAdapter = api.defaults.adapter;

type Entry = string | { pathname: string; state?: unknown };

function LocationProbe() {
  const l = useLocation();
  return <output data-testid="loc">{`${l.pathname}${l.search}${l.hash}`}</output>;
}

function renderApp(entry: Entry | Entry[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const entries = Array.isArray(entry) ? entry : [entry];
  const utils = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
        <LocationProbe />
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { qc, ...utils };
}

function signedIn() {
  localStorage.setItem(REFRESH_KEY, 'R1');
  useAuthStore.setState({ accessToken: 'A1', refreshToken: 'R1', lastRefreshError: null, sessionEnd: null });
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.crash = false;
  localStorage.clear();
  useAuthStore.getState().clear();
  useAuthStore.setState({ sessionEnd: null });
  mocks.status.mockResolvedValue({ is_bootstrapped: true, user_count: 1, workspace_count: 1 });
  mocks.config.mockResolvedValue({ allow_public_signup: true, terms_version: '1', email_enabled: true });
  mocks.logout.mockResolvedValue(undefined);
});
afterEach(() => {
  vi.restoreAllMocks();
  api.defaults.adapter = originalAdapter;
});

describe('signed-out users', () => {
  it('go to /login, never render the shell, and come back to the full URL after sign-in', async () => {
    mocks.login.mockResolvedValue(pair('A1', 'R1'));
    renderApp('/runs/r1?tab=trials#best');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
    expect(mocks.runResultsEffect).not.toHaveBeenCalled();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'secret-pass');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(
      await screen.findByText('RUN RESULTS at /runs/r1?tab=trials#best'),
    ).toBeInTheDocument();
  });

  it('see a full-page loader, not the shell, while the session is restored', async () => {
    localStorage.setItem(REFRESH_KEY, 'R1');
    useAuthStore.setState({ refreshToken: 'R1' });
    let resolve!: (v: unknown) => void;
    vi.spyOn(axios, 'post').mockReturnValue(new Promise((r) => (resolve = r)) as never);
    renderApp('/runs/r1');
    expect(await screen.findByText('Restoring session…')).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
    expect(mocks.runResultsEffect).not.toHaveBeenCalled();
    await act(async () => resolve({ data: pair('A2', 'R2') }));
    expect(await screen.findByText('RUN RESULTS at /runs/r1')).toBeInTheDocument();
  });

  it('wait for the setup status before anything renders', () => {
    mocks.status.mockReturnValue(new Promise(() => {}));
    signedIn();
    renderApp('/');
    expect(screen.getByRole('status', { name: 'Loading the app' })).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
  });
});

describe('/go/:section', () => {
  it('signed-out users sign in and then land on the resolved section', async () => {
    mocks.login.mockResolvedValue(pair('A1', 'R1'));
    renderApp('/go/runs');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'secret-pass');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(screen.getByTestId('loc').textContent).toMatch(/^\/workspaces/));
  });

  it('signed-in users are redirected (replace) to the section of their last project', async () => {
    signedIn();
    useAuthStore.setState({ user: { id: 'u1', email: 'a@b.co' } as never });
    localStorage.setItem(
      'mlflow.nav-memory.v1:u1',
      JSON.stringify({ last: { wsId: 'w1', projectId: 'p1' }, lastWorkspace: 'w1', byWorkspace: { w1: 'p1' } }),
    );
    renderApp('/go/runs');
    expect(await screen.findByText('PAGE ProjectRuns')).toBeInTheDocument();
    expect(screen.getByTestId('loc').textContent).toBe('/workspaces/w1/projects/p1/runs');
  });
});

describe('first run', () => {
  beforeEach(() => {
    mocks.status.mockResolvedValue({ is_bootstrapped: false, user_count: 0, workspace_count: 0 });
  });

  it.each(['/', '/runs/r1', '/login', '/signup', '/no/such/page'])('%s goes to /setup', async (path) => {
    renderApp(path);
    expect(await screen.findByRole('heading', { name: /welcome to mymlflow/i })).toBeInTheDocument();
  });

  it('old legal routes send the reader to the public legal pages, even before setup', async () => {
    renderApp('/legal/terms');
    const link = await screen.findByRole('link', { name: /terms of use/i });
    expect(link).toHaveAttribute('href', 'https://mymlflow.com/legal/terms/');
    expect(redirectTo).toHaveBeenCalledWith('https://mymlflow.com/legal/terms/');
  });

  it('once bootstrapped, /setup goes to /login', async () => {
    mocks.status.mockResolvedValue({ is_bootstrapped: true, user_count: 1, workspace_count: 1 });
    renderApp('/setup');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });
});

describe('signed-in users on guest pages', () => {
  it.each(['/login', '/signup', '/setup', '/forgot-password'])('%s goes to the app home', async (path) => {
    signedIn();
    renderApp(path);
    expect(await screen.findByText('HOME PAGE')).toBeInTheDocument();
  });

  it('/login honours the return path', async () => {
    signedIn();
    renderApp({ pathname: '/login', state: { from: '/runs/r9?x=1' } });
    expect(await screen.findByText('RUN RESULTS at /runs/r9?x=1')).toBeInTheDocument();
  });

  it('a stored session on /login is restored, then forwarded home', async () => {
    localStorage.setItem(REFRESH_KEY, 'R1');
    useAuthStore.setState({ refreshToken: 'R1' });
    vi.spyOn(axios, 'post').mockResolvedValue({ data: pair('A2', 'R2') });
    renderApp('/login');
    expect(await screen.findByText('HOME PAGE')).toBeInTheDocument();
  });
});

describe('history', () => {
  it('Back after sign-in skips the login page (redirects replace history)', async () => {
    mocks.login.mockResolvedValue(pair('A1', 'R1'));
    renderApp(['/legal/terms', '/']);
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'secret-pass');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    await screen.findByText('HOME PAGE');
    await user.click(screen.getByRole('button', { name: 'BROWSER BACK' }));
    // Straight back to the page before the app, not to /login.
    expect(await screen.findByRole('link', { name: /terms of use/i })).toBeInTheDocument();
  });
});

describe('expired session', () => {
  function serve401() {
    api.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
      throw new AxiosError('unauthorized', 'ERR_BAD_REQUEST', config, null, {
        data: {},
        status: 401,
        statusText: '',
        headers: {},
        config,
      });
    };
  }

  it('a rejected refresh clears the session, explains it, and returns after sign-in', async () => {
    signedIn();
    serve401();
    vi.spyOn(axios, 'post').mockRejectedValue(http(401));
    mocks.login.mockResolvedValue(pair('A5', 'R5'));
    renderApp('/runs/r1?tab=log');
    expect(await screen.findByText('RUN RESULTS at /runs/r1?tab=log')).toBeInTheDocument();

    await act(async () => {
      await api.get('/probe').catch(() => undefined);
    });
    expect(await screen.findByText('Your session expired. Sign in again to continue.')).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();

    api.defaults.adapter = originalAdapter;
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'secret-pass');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('RUN RESULTS at /runs/r1?tab=log')).toBeInTheDocument();
    expect(screen.queryByText(/session expired/i)).toBeNull();
  });

  it.each([0, 500, 503])('a refresh failing with %s keeps the user signed in', async (status) => {
    signedIn();
    serve401();
    vi.spyOn(axios, 'post').mockRejectedValue(status ? http(status) : new Error('Network Error'));
    renderApp('/runs/r1');
    await screen.findByText('RUN RESULTS at /runs/r1');
    await act(async () => {
      await api.get('/probe').catch(() => undefined);
    });
    expect(screen.getByText('RUN RESULTS at /runs/r1')).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBe('R1');
    expect(localStorage.getItem(REFRESH_KEY)).toBe('R1');
  });
});

describe('sign-out', () => {
  it('revokes the token, clears cache and per-user storage, keeps device prefs, lands on /login', async () => {
    signedIn();
    localStorage.setItem('pycaret.getStarted.dismissed.w1', '1');
    localStorage.setItem('pycaret-nav-closed-groups', '["models"]');
    localStorage.setItem('pycaret-ui-prefs', '{"state":{"theme":"dark"}}');
    localStorage.setItem('pycaret-lang', 'es');
    localStorage.setItem('pycaret.cookieNotice.dismissed', '1');
    localStorage.setItem('unrelated.key', 'x');
    sessionStorage.setItem('draft', 'y');
    const { qc } = renderApp('/runs/r1');
    await screen.findByText('RUN RESULTS at /runs/r1');
    qc.setQueryData(['runs', 'r1'], { secret: true });

    await act(() => signOut());
    expect(mocks.logout).toHaveBeenCalledWith('R1');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.queryByText(/session expired|another tab/i)).toBeNull();
    await waitFor(() => expect(qc.getQueryData(['runs', 'r1'])).toBeUndefined());
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();
    expect(localStorage.getItem('pycaret.getStarted.dismissed.w1')).toBeNull();
    expect(localStorage.getItem('pycaret-nav-closed-groups')).toBeNull();
    expect(localStorage.getItem('pycaret-ui-prefs')).not.toBeNull();
    expect(localStorage.getItem('pycaret-lang')).toBe('es');
    expect(localStorage.getItem('pycaret.cookieNotice.dismissed')).toBe('1');
    expect(localStorage.getItem('unrelated.key')).toBe('x');
    expect(sessionStorage.getItem('draft')).toBeNull();
  });

  it('signs out locally even when the server is unreachable', async () => {
    signedIn();
    mocks.logout.mockRejectedValue(new Error('Network Error'));
    renderApp('/');
    await screen.findByText('HOME PAGE');
    await act(() => signOut());
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it('after an explicit sign-out, Back to a protected page does not loop', async () => {
    signedIn();
    renderApp('/runs/r1');
    await screen.findByText('RUN RESULTS at /runs/r1');
    await act(() => signOut());
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    // A second render pass stays put on /login (no redirect ping-pong).
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });
});

describe('cross-tab sign-out', () => {
  it('another tab removing the token signs this tab out and explains why', async () => {
    signedIn();
    const { qc } = renderApp('/runs/r1?tab=a');
    await screen.findByText('RUN RESULTS at /runs/r1?tab=a');
    qc.setQueryData(['runs', 'r1'], { secret: true });

    act(() => {
      localStorage.removeItem(REFRESH_KEY);
      window.dispatchEvent(new StorageEvent('storage', { key: REFRESH_KEY, oldValue: 'R1', newValue: null }));
    });
    expect(await screen.findByText('You signed out in another tab.')).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBeNull();
    await waitFor(() => expect(qc.getQueryData(['runs', 'r1'])).toBeUndefined());
  });

  it('a sign-in in another tab restores this tab on /login', async () => {
    vi.spyOn(axios, 'post').mockResolvedValue({ data: pair('A7', 'R7') });
    renderApp('/login');
    await screen.findByRole('heading', { name: 'Sign in' });
    act(() => {
      localStorage.setItem(REFRESH_KEY, 'R6');
      window.dispatchEvent(new StorageEvent('storage', { key: REFRESH_KEY, oldValue: null, newValue: 'R6' }));
    });
    expect(await screen.findByText('HOME PAGE')).toBeInTheDocument();
  });
});

describe('sign-up disabled', () => {
  beforeEach(() => {
    mocks.config.mockResolvedValue({ allow_public_signup: false, terms_version: '1', email_enabled: true });
  });

  it('/signup explains it is closed and shows no form', async () => {
    renderApp('/signup');
    expect(await screen.findByRole('heading', { name: 'Sign-up is closed' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).toBeNull();
  });

  it('/login hides the sign-up link', async () => {
    renderApp('/login');
    await screen.findByRole('link', { name: 'Forgot password?' });
    expect(screen.queryByRole('link', { name: 'Create one' })).toBeNull();
  });

  it('/signup never flashes the form while the config loads', () => {
    mocks.config.mockReturnValue(new Promise(() => {}));
    renderApp('/signup');
    expect(screen.queryByLabelText('Password')).toBeNull();
  });
});

describe('unknown routes and crashes', () => {
  it('shows a 404 with a link home and a page title', async () => {
    renderApp('/definitely/not/a/page');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to home' })).toHaveAttribute('href', '/');
    expect(document.title).toBe(`Page not found · ${TITLE_BRAND}`);
  });

  it('the 404 home link leads to the app home for a signed-in user', async () => {
    signedIn();
    renderApp('/nope');
    fireEvent.click(await screen.findByRole('link', { name: 'Go to home' }));
    expect(await screen.findByText('HOME PAGE')).toBeInTheDocument();
  });

  it('a render error shows the friendly crash screen with a reload button', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    mocks.crash = true;
    signedIn();
    renderApp('/runs/r1');
    expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reload page' })).toBeInTheDocument();
    expect(screen.getByText('kaboom')).toBeInTheDocument();
  });
});

describe('document title', () => {
  it('names the page and the brand', async () => {
    renderApp('/login');
    await screen.findByRole('heading', { name: 'Sign in' });
    expect(document.title).toBe(`Sign in · ${TITLE_BRAND}`);
  });

  it('follows navigation', async () => {
    signedIn();
    renderApp('/runs/r1');
    await screen.findByText(/RUN RESULTS/);
    expect(document.title).toBe(`Run · ${TITLE_BRAND}`);
  });
});

describe('navigation redesign routes', () => {
  const cases: Array<[string, string, string]> = [
    ['/workspaces/w1/home', '/workspaces/w1', 'PAGE WorkspaceHome'],
    ['/workspaces/w1/home?new=project#x', '/workspaces/w1?new=project#x', 'PAGE WorkspaceHome'],
    ['/runs/r1/results', '/runs/r1?tab=leaderboard', 'RUN RESULTS'],
    ['/runs/r1/results?x=1#h', '/runs/r1?x=1&tab=leaderboard#h', 'RUN RESULTS'],
    ['/runs/r1/compare?a=t1&b=t2', '/runs/r1?a=t1&b=t2&tab=compare', 'RUN RESULTS'],
    ['/runs/r1/forecast', '/runs/r1?tab=forecast', 'RUN RESULTS'],
    ['/workspaces/w1/approvals', '/workspaces/w1/models?tab=approvals', 'PAGE RegisteredModels'],
    ['/workspaces/w1/approvals?project=p1', '/workspaces/w1/models?project=p1&tab=approvals', 'PAGE RegisteredModels'],
    ['/workspaces/w1/lineage', '/workspaces/w1/models?tab=lineage', 'PAGE RegisteredModels'],
    ['/workspaces/w1/lineage?project=p1', '/workspaces/w1/models?project=p1&tab=lineage', 'PAGE RegisteredModels'],
    ['/workspaces/w1/monitoring', '/workspaces/w1/deployments?tab=health', 'PAGE Deployments'],
    ['/workspaces/w1/monitoring?project=p1', '/workspaces/w1/deployments?project=p1&tab=health', 'PAGE Deployments'],
    ['/workspaces/w1/drift', '/workspaces/w1/deployments?tab=health', 'PAGE Deployments'],
    ['/workspaces/w1/drift?project=p1', '/workspaces/w1/deployments?project=p1&tab=health', 'PAGE Deployments'],
    ['/workspaces/w1/admin', '/workspaces/w1/settings', 'PAGE AdminWorkspace'],
    ['/workspaces/w1/members', '/workspaces/w1/settings/members', 'PAGE WorkspaceMembers'],
    ['/workspaces/w1/billing', '/workspaces/w1/settings/usage', 'PAGE UsagePlan'],
    ['/workspaces/w1/connections', '/workspaces/w1/settings/connections#connections', 'PAGE Connections'],
    ['/workspaces/w1/secrets', '/workspaces/w1/settings/connections#secrets', 'PAGE Secrets'],
    ['/workspaces/w1/llm', '/workspaces/w1/settings/integrations#llm', 'PAGE LLMSettings'],
    ['/workspaces/w1/admin/integrations', '/workspaces/w1/settings/integrations', 'PAGE AdminIntegrations'],
    ['/workspaces/w1/webhooks', '/workspaces/w1/settings/integrations#webhooks', 'PAGE Webhooks'],
    ['/workspaces/w1/git', '/workspaces/w1/settings/integrations#git', 'PAGE GitRepositories'],
    // nav-personas: daily-work places left Settings; their old settings URLs follow them.
    ['/workspaces/w1/settings/automation', '/workspaces/w1/schedules', 'PAGE Schedules'],
    ['/workspaces/w1/settings/templates', '/workspaces/w1/templates', 'PAGE ExperimentTemplates'],
    ['/workspaces/w1/settings/knowledge', '/workspaces/w1/knowledge', 'PAGE Knowledge'],
    ['/workspaces/w1/settings/metrics', '/workspaces/w1/metrics', 'PAGE MetricDefinitions'],
    ['/workspaces/w1/settings/metrics#model-breadth', '/workspaces/w1/model-extensions', 'PAGE ModelBreadth'],
    ['/workspaces/w1/settings/automation#scheduled-reports', '/workspaces/w1/subscriptions', 'PAGE ScheduledReports'],
    ['/workspaces/w1/settings/semantic', '/workspaces/w1/semantic-models', 'PAGE SemanticModels'],
    ['/workspaces/w1/scheduled-reports', '/workspaces/w1/subscriptions', 'PAGE ScheduledReports'],
    ['/admin', '/admin/users', 'PAGE AdminUsers'],
    ['/admin/audit', '/admin/users?tab=audit', 'PAGE AdminUsers'],
    ['/admin/queues', '/admin/users?tab=queues', 'PAGE AdminUsers'],
    ['/account/profile', '/account', 'PAGE AccountSettings'],
    ['/account/api-keys', '/account?tab=api-keys', 'PAGE AccountSettings'],
  ];

  it.each(cases)('%s redirects to %s', async (from, to, marker) => {
    signedIn();
    renderApp(from);
    // The first settings case also loads the lazy settings hub: give it room.
    expect(await screen.findByText(new RegExp(marker), undefined, { timeout: 10_000 })).toBeInTheDocument();
    expect(screen.getByTestId('loc').textContent).toBe(to);
  });

  it.each([
    ['/workspaces', 'HOME PAGE'],
    ['/workspaces/w1/projects/p1/runs', 'PAGE ProjectRuns'],
    ['/workspaces/w1/settings', 'PAGE AdminWorkspace'],
    ['/workspaces/w1/settings/general', 'PAGE AdminWorkspace'],
    ['/workspaces/w1/settings/members', 'PAGE WorkspaceMembers'],
    ['/workspaces/w1/settings/usage', 'PAGE UsagePlan'],
    ['/workspaces/w1/settings/connections', 'PAGE Secrets'],
    ['/workspaces/w1/settings/integrations', 'PAGE Webhooks'],
    ['/workspaces/w1/schedules', 'PAGE Schedules'],
    ['/workspaces/w1/templates', 'PAGE ExperimentTemplates'],
    ['/workspaces/w1', 'PAGE WorkspaceHome'],
    ['/workspaces/w1/projects', 'PAGE WorkspaceDetail'],
    ['/workspaces/w1/dashboards', 'PAGE Dashboards'],
    ['/workspaces/w1/queries', 'PAGE Queries'],
    ['/workspaces/w1/agents', 'PAGE Agents'],
    ['/workspaces/w1/knowledge', 'PAGE Knowledge'],
    ['/workspaces/w1/audit-logs', 'PAGE WorkspaceAuditLogs'],
  ])('%s renders without redirecting', async (path, marker) => {
    signedIn();
    renderApp(path);
    if (marker === 'PAGE ProjectRuns') {
      await waitFor(() => expect(screen.getByTestId('loc')).toHaveTextContent(path));
    } else {
      expect(await screen.findByText(marker)).toBeInTheDocument();
    }
    expect(screen.getByTestId('loc')).toHaveTextContent(path);
  });

  it('an unknown settings tab is a 404', async () => {
    signedIn();
    renderApp('/workspaces/w1/settings/nope');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument();
  });
});
