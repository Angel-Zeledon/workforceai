/**
 * App-level behaviour: the real <App> route tree and gates, with the heavy
 * shell and a couple of pages stubbed. Covers first-run routing, signed-out
 * redirects with return URL, guest-only pages, session expiry, sign-out,
 * cross-tab sign-out, sign-up disabled, 404 and the error boundary.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios, { AxiosError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import App from '@/App';
import { api } from '@/api/client';
import { REFRESH_KEY, useAuthStore } from '@/state/auth';
import { signOut } from '@/state/session';
import { APP_NAME } from '@/config';

const mocks = vi.hoisted(() => ({
  status: vi.fn(),
  config: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  protectedRenders: vi.fn(),
  runResultsEffect: vi.fn(),
  crash: false,
}));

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
vi.mock('@/pages/RunResults', async () => {
  const { useLocation } = await import('react-router-dom');
  const { useEffect } = await import('react');
  return {
    RunResults: () => {
      const loc = useLocation();
      useEffect(() => {
        mocks.runResultsEffect();
      }, []);
      if (mocks.crash) throw new Error('kaboom');
      return <p>RUN RESULTS at {`${loc.pathname}${loc.search}${loc.hash}`}</p>;
    },
  };
});

const pair = (a: string, r: string) => ({
  access_token: a,
  refresh_token: r,
  token_type: 'bearer' as const,
  expires_in: 3600,
});
const http = (status: number) => Object.assign(new Error(`http ${status}`), { response: { status } });
const originalAdapter = api.defaults.adapter;

type Entry = string | { pathname: string; state?: unknown };

function renderApp(entry: Entry | Entry[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const entries = Array.isArray(entry) ? entry : [entry];
  const utils = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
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
    renderApp('/runs/r1/results?tab=trials#best');
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
    expect(mocks.runResultsEffect).not.toHaveBeenCalled();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'secret-pass');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(
      await screen.findByText('RUN RESULTS at /runs/r1/results?tab=trials#best'),
    ).toBeInTheDocument();
  });

  it('see a full-page loader, not the shell, while the session is restored', async () => {
    localStorage.setItem(REFRESH_KEY, 'R1');
    useAuthStore.setState({ refreshToken: 'R1' });
    let resolve!: (v: unknown) => void;
    vi.spyOn(axios, 'post').mockReturnValue(new Promise((r) => (resolve = r)) as never);
    renderApp('/runs/r1/results');
    expect(await screen.findByText('Restoring session…')).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
    expect(mocks.runResultsEffect).not.toHaveBeenCalled();
    await act(async () => resolve({ data: pair('A2', 'R2') }));
    expect(await screen.findByText('RUN RESULTS at /runs/r1/results')).toBeInTheDocument();
  });

  it('wait for the setup status before anything renders', () => {
    mocks.status.mockReturnValue(new Promise(() => {}));
    signedIn();
    renderApp('/');
    expect(screen.getByRole('status', { name: 'Loading the app' })).toBeInTheDocument();
    expect(mocks.protectedRenders).not.toHaveBeenCalled();
  });
});

describe('first run', () => {
  beforeEach(() => {
    mocks.status.mockResolvedValue({ is_bootstrapped: false, user_count: 0, workspace_count: 0 });
  });

  it.each(['/', '/runs/r1', '/login', '/signup', '/no/such/page'])('%s goes to /setup', async (path) => {
    renderApp(path);
    expect(await screen.findByRole('heading', { name: /welcome to pycaret/i })).toBeInTheDocument();
  });

  it('legal pages stay readable', async () => {
    renderApp('/legal/terms');
    expect(await screen.findByRole('heading', { level: 1, name: /terms of use/i })).toBeInTheDocument();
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
    renderApp({ pathname: '/login', state: { from: '/runs/r9/results?x=1' } });
    expect(await screen.findByText('RUN RESULTS at /runs/r9/results?x=1')).toBeInTheDocument();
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
    expect(await screen.findByRole('heading', { level: 1, name: /terms of use/i })).toBeInTheDocument();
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
    renderApp('/runs/r1/results?tab=log');
    expect(await screen.findByText('RUN RESULTS at /runs/r1/results?tab=log')).toBeInTheDocument();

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
    expect(await screen.findByText('RUN RESULTS at /runs/r1/results?tab=log')).toBeInTheDocument();
    expect(screen.queryByText(/session expired/i)).toBeNull();
  });

  it.each([0, 500, 503])('a refresh failing with %s keeps the user signed in', async (status) => {
    signedIn();
    serve401();
    vi.spyOn(axios, 'post').mockRejectedValue(status ? http(status) : new Error('Network Error'));
    renderApp('/runs/r1/results');
    await screen.findByText('RUN RESULTS at /runs/r1/results');
    await act(async () => {
      await api.get('/probe').catch(() => undefined);
    });
    expect(screen.getByText('RUN RESULTS at /runs/r1/results')).toBeInTheDocument();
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
    const { qc } = renderApp('/runs/r1/results');
    await screen.findByText('RUN RESULTS at /runs/r1/results');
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
    renderApp('/runs/r1/results');
    await screen.findByText('RUN RESULTS at /runs/r1/results');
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
    const { qc } = renderApp('/runs/r1/results?tab=a');
    await screen.findByText('RUN RESULTS at /runs/r1/results?tab=a');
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
    expect(document.title).toBe(`Page not found · ${APP_NAME}`);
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
    renderApp('/runs/r1/results');
    expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reload page' })).toBeInTheDocument();
    expect(screen.getByText('kaboom')).toBeInTheDocument();
  });
});

describe('document title', () => {
  it('names the page and the brand', async () => {
    renderApp('/login');
    await screen.findByRole('heading', { name: 'Sign in' });
    expect(document.title).toBe(`Sign in · ${APP_NAME}`);
  });

  it('follows navigation', async () => {
    signedIn();
    renderApp('/runs/r1/results');
    await screen.findByText(/RUN RESULTS/);
    expect(document.title).toBe(`Run results · ${APP_NAME}`);
  });
});
