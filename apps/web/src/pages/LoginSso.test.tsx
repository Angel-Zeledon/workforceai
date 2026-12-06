import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const m = vi.hoisted(() => ({
  config: vi.fn(),
  login: vi.fn(),
  discover: vi.fn(),
  setTokens: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: m.config, login: m.login },
  ssoApi: { discover: m.discover, startUrl: (e: string) => `/api/v1/auth/sso/start?email=${encodeURIComponent(e)}` },
  setupApi: { status: vi.fn().mockResolvedValue({ is_bootstrapped: true, user_count: 1, workspace_count: 1 }) },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));
vi.mock('@/state/auth', () => ({
  useAuthStore: (sel: (s: { setTokens: unknown; sessionEnd: null }) => unknown) =>
    sel({ setTokens: m.setTokens, sessionEnd: null }),
}));

import { Login } from '@/pages/Login';

function renderAt(path = '/login') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<Login />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const assign = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  m.config.mockResolvedValue({ allow_public_signup: false, terms_version: '1', sso_enabled: true });
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...window.location, assign },
  });
});

describe('Login with single sign-on', () => {
  it('replaces the password by the organization button for an SSO domain', async () => {
    m.discover.mockResolvedValue({ sso: true, enforced: false });
    renderAt();
    await userEvent.type(await screen.findByLabelText('Email'), 'ada@acme.test');
    const go = await screen.findByRole('button', { name: 'Continue with your organization account' });
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
    await userEvent.click(go);
    expect(assign).toHaveBeenCalledWith('/api/v1/auth/sso/start?email=ada%40acme.test');
    expect(m.login).not.toHaveBeenCalled();
    // the person can still choose a password
    await userEvent.click(screen.getByRole('button', { name: 'Use a password instead' }));
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
  });

  it('keeps the password form for other domains and never asks without an email', async () => {
    m.discover.mockResolvedValue({ sso: false, enforced: false });
    renderAt();
    await userEvent.type(await screen.findByLabelText('Email'), 'bob@other.test');
    await waitFor(() => expect(m.discover).toHaveBeenCalledWith('bob@other.test'));
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Continue with your organization account' })).not.toBeInTheDocument();
  });

  it('does not call discovery when no workspace uses SSO', async () => {
    m.config.mockResolvedValue({ allow_public_signup: false, terms_version: '1', sso_enabled: false });
    renderAt();
    await userEvent.type(await screen.findByLabelText('Email'), 'bob@other.test');
    await new Promise((r) => setTimeout(r, 600));
    expect(m.discover).not.toHaveBeenCalled();
  });

  it('shows a plain message for ?sso_error', async () => {
    renderAt('/login?sso_error=sso_account_exists');
    expect(await screen.findByRole('alert')).toHaveTextContent('An account with this email already exists here.');
    expect(screen.getByText('Single sign-on did not complete')).toBeInTheDocument();
  });

  it('falls back for an unknown error code', async () => {
    renderAt('/login?sso_error=whatever');
    expect(await screen.findByRole('alert')).toHaveTextContent('Single sign-on failed.');
  });
});
