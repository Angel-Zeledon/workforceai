import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Login } from '@/pages/Login';
import { DemoBanner } from '@/components/Demo';
import { demoLandingPath } from '@/components/Demo.helpers';
import { REFRESH_KEY, useAuthStore } from '@/state/auth';
import type { DemoSession, User } from '@/api/types';

const mocks = vi.hoisted(() => ({ config: vi.fn(), startDemo: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: mocks.config, startDemo: mocks.startDemo, login: vi.fn() },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

const SESSION: DemoSession = {
  access_token: 'A',
  refresh_token: 'R',
  token_type: 'bearer',
  expires_in: 3600,
  demo: {
    expires_at: '2026-11-23T10:00:00+00:00',
    workspace_id: 'ws1',
    project_id: 'p1',
    pipeline_spec_id: 's1',
  },
};

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname}</p>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function axiosError(status: number, detail: unknown) {
  return Object.assign(new Error(String(status)), {
    isAxiosError: true,
    response: { status, data: { detail } },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null, sessionEnd: null });
  mocks.config.mockResolvedValue({
    allow_public_signup: true,
    terms_version: '1',
    demo_enabled: true,
  });
});
afterEach(() => vi.useRealTimers());

describe('Try the demo', () => {
  it('is hidden when the server has the demo off', async () => {
    mocks.config.mockResolvedValue({ allow_public_signup: true, terms_version: '1' });
    renderAt('/login');
    await screen.findByRole('link', { name: /create one/i });
    expect(screen.queryByRole('button', { name: /try the demo/i })).toBeNull();
  });

  it('starts only on a click, then signs in and lands on the demo pipeline', async () => {
    mocks.startDemo.mockResolvedValue(SESSION);
    renderAt('/login?demo=1');
    const button = await screen.findByRole('button', { name: /try the demo/i });
    expect(screen.getByText(/try mymlflow with a demo account/i)).toBeInTheDocument();
    expect(mocks.startDemo).not.toHaveBeenCalled();
    await userEvent.click(button);
    expect(await screen.findByTestId('where')).toHaveTextContent(
      '/workspaces/ws1/projects/p1/pipeline-studio/s1',
    );
    expect(mocks.startDemo).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().accessToken).toBe('A');
    expect(localStorage.getItem(REFRESH_KEY)).toBe('R');
  });

  it('is a secondary option below the form without ?demo=1', async () => {
    renderAt('/login');
    await screen.findByRole('button', { name: /try the demo/i });
    expect(screen.queryByText(/try mymlflow with a demo account/i)).toBeNull();
    expect(screen.getByRole('link', { name: /terms of use/i })).toHaveAttribute('href', 'https://mymlflow.com/legal/terms/');
  });

  it('explains a used demo with Contact sales and Create account', async () => {
    mocks.startDemo.mockRejectedValue(
      axiosError(409, {
        code: 'demo_already_used',
        message: 'Server-side English text that must never be shown.',
      }),
    );
    renderAt('/login');
    await userEvent.click(await screen.findByRole('button', { name: /try the demo/i }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/already used your free demo from this network/i);
    expect(alert).not.toHaveTextContent(/server-side english/i);
    expect(within(alert).getByRole('link', { name: /contact sales/i })).toHaveAttribute(
      'href',
      'mailto:sales@mlflow.es',
    );
    expect(within(alert).getByRole('link', { name: /create account/i })).toHaveAttribute(
      'href',
      '/signup',
    );
  });

  it('offers no Create account when public sign-up is closed', async () => {
    mocks.config.mockResolvedValue({
      allow_public_signup: false,
      terms_version: '1',
      demo_enabled: true,
    });
    mocks.startDemo.mockRejectedValue(axiosError(409, { code: 'demo_already_used', message: 'used' }));
    renderAt('/login');
    await userEvent.click(await screen.findByRole('button', { name: /try the demo/i }));
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('link', { name: /contact sales/i })).toBeInTheDocument();
    expect(within(alert).queryByRole('link', { name: /create account/i })).toBeNull();
  });

  it('shows other failures inline', async () => {
    mocks.startDemo.mockRejectedValue(
      axiosError(429, { code: 'demo_capacity', message: 'Too many demos are running right now.' }),
    );
    renderAt('/login');
    await userEvent.click(await screen.findByRole('button', { name: /try the demo/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/too many demos/i);
  });
});

describe('demo ended', () => {
  it('a demo_expired refresh ends the session as demoExpired', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue(
      axiosError(401, { code: 'demo_expired', message: 'Your demo has ended.' }),
    );
    localStorage.setItem(REFRESH_KEY, 'R1');
    useAuthStore.setState({ refreshToken: 'R1' });
    expect(await useAuthStore.getState().refresh()).toBe(false);
    expect(useAuthStore.getState().sessionEnd).toBe('demoExpired');
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();
    vi.restoreAllMocks();
  });

  it('login shows the ended screen with the same calls to action', async () => {
    useAuthStore.setState({ sessionEnd: 'demoExpired' });
    renderAt('/login');
    expect(await screen.findByText(/your demo has ended/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /contact sales/i })).toHaveAttribute(
      'href',
      'mailto:sales@mlflow.es',
    );
    expect(await screen.findByRole('link', { name: /create account/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /sign in with an existing account/i }));
    expect(await screen.findByRole('heading', { name: /sign in/i })).toBeInTheDocument();
  });
});

describe('DemoBanner', () => {
  const user = (expires: string | null, isDemo = true): User => ({
    id: 'u',
    email: 'demo-1@demo.invalid',
    display_name: 'Demo user',
    is_active: true,
    is_superuser: false,
    created_at: '2026-11-22T10:00:00Z',
    is_demo: isDemo,
    demo_expires_at: expires,
  });

  it('renders nothing for regular users', () => {
    const { container } = render(<DemoBanner user={user(null, false)} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('computes the hours left from expires_at', () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    vi.setSystemTime(new Date('2026-11-22T10:30:00Z'));
    render(<DemoBanner user={user('2026-11-23T10:00:00Z')} />);
    const banner = screen.getByRole('status');
    expect(banner).toHaveTextContent('Demo account — expires in 23h.');
    expect(within(banner).getByRole('link', { name: /contact sales to keep your work/i })).toHaveAttribute(
      'href',
      'mailto:sales@mlflow.es',
    );
  });

  it('treats a zone-less timestamp as UTC and counts down in minutes', () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    vi.setSystemTime(new Date('2026-11-23T09:20:00Z'));
    render(<DemoBanner user={user('2026-11-23T10:00:00')} />);
    expect(screen.getByRole('status')).toHaveTextContent('expires in 40 min.');
    act(() => {
      vi.setSystemTime(new Date('2026-11-23T10:01:00Z'));
      vi.advanceTimersByTime(60_000);
    });
    expect(screen.getByRole('status')).toHaveTextContent(/this demo has expired/i);
  });
});

describe('demoLandingPath', () => {
  it('falls back to the project, then the workspace', () => {
    expect(demoLandingPath({ ...SESSION, demo: { ...SESSION.demo, pipeline_spec_id: null } })).toBe(
      '/workspaces/ws1/projects/p1',
    );
    expect(
      demoLandingPath({
        ...SESSION,
        demo: { ...SESSION.demo, project_id: null, pipeline_spec_id: null },
      }),
    ).toBe('/workspaces/ws1');
  });
});
