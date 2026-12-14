import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Login } from '@/pages/Login';
import { useAuthStore } from '@/state/auth';
import { WebauthnCancelled } from '@/lib/webauthn';

const m = vi.hoisted(() => ({
  config: vi.fn(),
  login: vi.fn(),
  passkeyOptions: vi.fn(),
  passkeyLogin: vi.fn(),
  supported: vi.fn(() => true),
  getAssertion: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: m.config, login: m.login },
  ssoApi: { discover: vi.fn(), startUrl: () => '' },
  mfaApi: { passkeyOptions: m.passkeyOptions, passkeyLogin: m.passkeyLogin },
}));
vi.mock('@/lib/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/webauthn')>()),
  webauthnSupported: () => m.supported(),
  getAssertion: (o: unknown) => m.getAssertion(o),
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

const PAIR = { access_token: 'at', refresh_token: 'rt', token_type: 'bearer' as const, expires_in: 900 };
const CRED = { id: 'c1', rawId: 'c1', type: 'public-key', response: { clientDataJSON: 'x' } };

function apiError(status: number, code: string) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params: {} } } });
}

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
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

beforeEach(() => {
  vi.clearAllMocks();
  m.supported.mockReturnValue(true);
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null, sessionEnd: null });
  m.config.mockResolvedValue({ allow_public_signup: false, terms_version: '1' });
  m.passkeyOptions.mockResolvedValue({ options: { challenge: 'AA', allowCredentials: [] }, state: 'P1' });
});

describe('sign in with a passkey', () => {
  it('signs in without the password or the second step', async () => {
    m.getAssertion.mockResolvedValue(CRED);
    m.passkeyLogin.mockResolvedValue(PAIR);
    renderAt('/login');
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Sign in with a passkey' }));
    await waitFor(() => expect(m.passkeyLogin).toHaveBeenCalledWith({ state: 'P1', credential: CRED }));
    expect(m.getAssertion).toHaveBeenCalledWith({ challenge: 'AA', allowCredentials: [] });
    expect(m.login).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/'));
    expect(useAuthStore.getState().refreshToken).toBe('rt');
  });

  it('says so when the person cancels the browser prompt', async () => {
    m.getAssertion.mockRejectedValue(new WebauthnCancelled());
    renderAt('/login');
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Sign in with a passkey' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/cancelled or timed out/);
    expect(m.passkeyLogin).not.toHaveBeenCalled();
  });

  it('shows the API error for an unknown passkey and stays on the page', async () => {
    m.getAssertion.mockResolvedValue(CRED);
    m.passkeyLogin.mockRejectedValue(apiError(400, 'passkey_invalid'));
    renderAt('/login');
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Sign in with a passkey' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBeNull();
  });

  it('is hidden when the browser has no passkey support', async () => {
    m.supported.mockReturnValue(false);
    renderAt('/login');
    await screen.findByLabelText('Email');
    expect(screen.queryByRole('button', { name: 'Sign in with a passkey' })).toBeNull();
  });
});

describe('after single logout', () => {
  it('confirms the sign-out at the identity provider', async () => {
    m.supported.mockReturnValue(false);
    renderAt('/login?signed_out=1');
    expect(await screen.findByRole('status')).toHaveTextContent(/signed out here and at your organization/);
  });

  it('explains a failed identity provider logout', async () => {
    m.supported.mockReturnValue(false);
    renderAt('/login?sso_error=saml_logout_failed');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Signing out of your identity provider did not complete');
    expect(alert).toHaveTextContent(/did not confirm the sign-out/);
  });
});
