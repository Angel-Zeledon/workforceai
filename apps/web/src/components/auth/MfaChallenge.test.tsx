import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Login } from '@/pages/Login';
import { GoogleCallback } from '@/pages/GoogleCallback';
import { useAuthStore } from '@/state/auth';
import { mfaChallengeFrom, mfaChallengeFromHash } from './mfaChallenge.helpers';

const m = vi.hoisted(() => ({
  config: vi.fn(),
  login: vi.fn(),
  refresh: vi.fn(),
  loginMfa: vi.fn(),
  loginWebauthnOptions: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: m.config, login: m.login, refresh: m.refresh },
  ssoApi: { discover: vi.fn(), startUrl: () => '' },
  mfaApi: { loginMfa: m.loginMfa, loginWebauthnOptions: m.loginWebauthnOptions },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

const PAIR = { access_token: 'at', refresh_token: 'rt', token_type: 'bearer' as const, expires_in: 900 };

function apiError(status: number, code: string, params: Record<string, unknown> = {}) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params } } });
}

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname}</p>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/auth/google/callback" element={<GoogleCallback />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function passwordStep(methods: string[] = ['totp', 'recovery']) {
  m.login.mockRejectedValueOnce(apiError(401, 'mfa_required', { mfa_token: 'MFA1', methods }));
  renderAt('/login');
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText('Email'), 'ada@example.com');
  await user.type(screen.getByLabelText('Password'), 'secret-password');
  await user.click(screen.getByRole('button', { name: 'Sign in' }));
  await screen.findByRole('heading', { name: 'Two-step verification' });
  return user;
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  window.history.replaceState(null, '', '/');
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null, sessionEnd: null });
  m.config.mockResolvedValue({ allow_public_signup: false, terms_version: '1' });
});

afterEach(() => {
  delete (window as { PublicKeyCredential?: unknown }).PublicKeyCredential;
});

describe('challenge parsing', () => {
  it('reads the token and methods of a 401 mfa_required', () => {
    expect(mfaChallengeFrom(apiError(401, 'mfa_required', { mfa_token: 't', methods: ['totp', 'webauthn'] }))).toEqual({
      mfaToken: 't',
      methods: ['totp', 'webauthn'],
    });
    expect(mfaChallengeFrom(apiError(401, 'invalid_credentials'))).toBeNull();
    expect(mfaChallengeFrom(apiError(401, 'mfa_required', {}))).toBeNull();
  });

  it('reads the Google callback fragment', () => {
    expect(mfaChallengeFromHash('#mfa_token=abc&methods=totp,recovery')).toEqual({
      mfaToken: 'abc',
      methods: ['totp', 'recovery'],
    });
    expect(mfaChallengeFromHash('#rt=x')).toBeNull();
  });
});

describe('sign-in with two-factor authentication', () => {
  it('asks for the code after the password and signs in with it', async () => {
    m.loginMfa.mockResolvedValue(PAIR);
    const user = await passwordStep();
    expect(screen.queryByRole('alert')).toBeNull();
    const verify = screen.getByRole('button', { name: 'Verify' });
    expect(verify).toBeDisabled();
    await user.type(screen.getByLabelText('Authentication code'), '123 456');
    await user.click(verify);
    await waitFor(() => expect(m.loginMfa).toHaveBeenCalledWith({ mfa_token: 'MFA1', code: '123456' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/'));
    expect(useAuthStore.getState().refreshToken).toBe('rt');
  });

  it('accepts a recovery code instead', async () => {
    m.loginMfa.mockResolvedValue(PAIR);
    const user = await passwordStep();
    await user.click(screen.getByRole('button', { name: 'Use a recovery code' }));
    await user.type(screen.getByLabelText('Recovery code'), 'abcd-efgh-ijkl');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() =>
      expect(m.loginMfa).toHaveBeenCalledWith({ mfa_token: 'MFA1', recovery_code: 'abcd-efgh-ijkl' }),
    );
    expect(screen.getByRole('button', { name: 'Use your authenticator app' })).toBeInTheDocument();
  });

  it('stays on the step with an error when the code is wrong', async () => {
    m.loginMfa.mockRejectedValue(apiError(400, 'mfa_code_invalid'));
    const user = await passwordStep();
    const input = screen.getByLabelText('Authentication code');
    await user.type(input, '000000');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(input).toHaveValue('');
    expect(screen.getByRole('heading', { name: 'Two-step verification' })).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBeNull();
  });

  it('shows the rate-limit message on 429', async () => {
    m.loginMfa.mockRejectedValue(apiError(429, 'too_many_requests'));
    const user = await passwordStep();
    await user.type(screen.getByLabelText('Authentication code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/too many/i);
  });

  it('goes back to the password step when the pending sign-in expired', async () => {
    m.loginMfa.mockRejectedValue(apiError(401, 'mfa_token_expired'));
    const user = await passwordStep();
    await user.type(screen.getByLabelText('Authentication code'), '123456');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/took too long/i);
    expect(screen.getByLabelText('Password')).toHaveValue('');
    expect(screen.queryByRole('heading', { name: 'Two-step verification' })).toBeNull();
  });

  it('back to sign in leaves the second step', async () => {
    const user = await passwordStep();
    await user.click(screen.getByRole('button', { name: 'Back to sign in' }));
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('offers the security key only when the account has one and the browser supports it', async () => {
    const user = await passwordStep(['totp', 'webauthn', 'recovery']);
    expect(screen.queryByRole('button', { name: 'Use a security key' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Back to sign in' }));
  });

  it('signs in with a security key', async () => {
    (window as { PublicKeyCredential?: unknown }).PublicKeyCredential = function PublicKeyCredential() {};
    const get = vi.fn().mockResolvedValue({
      id: 'BAU',
      rawId: new Uint8Array([4, 5]).buffer,
      type: 'public-key',
      response: {
        clientDataJSON: new Uint8Array([1]).buffer,
        authenticatorData: new Uint8Array([2]).buffer,
        signature: new Uint8Array([3]).buffer,
        userHandle: null,
      },
    });
    Object.defineProperty(navigator, 'credentials', { value: { get }, configurable: true });
    m.loginWebauthnOptions.mockResolvedValue({ options: { challenge: 'AQID', allowCredentials: [] }, state: 'ST' });
    m.loginMfa.mockResolvedValue(PAIR);
    const user = await passwordStep(['webauthn', 'recovery']);
    await user.click(screen.getByRole('button', { name: 'Use a security key' }));
    await waitFor(() =>
      expect(m.loginMfa).toHaveBeenCalledWith({
        mfa_token: 'MFA1',
        webauthn: {
          state: 'ST',
          credential: {
            id: 'BAU',
            rawId: 'BAU',
            type: 'public-key',
            response: { clientDataJSON: 'AQ', authenticatorData: 'Ag', signature: 'Aw' },
          },
        },
      }),
    );
    expect(m.loginWebauthnOptions).toHaveBeenCalledWith('MFA1');
    delete (navigator as { credentials?: unknown }).credentials;
  });

  it('says so when the security key prompt is dismissed', async () => {
    (window as { PublicKeyCredential?: unknown }).PublicKeyCredential = function PublicKeyCredential() {};
    const err = Object.assign(new Error('no'), { name: 'NotAllowedError' });
    Object.defineProperty(navigator, 'credentials', { value: { get: vi.fn().mockRejectedValue(err) }, configurable: true });
    m.loginWebauthnOptions.mockResolvedValue({ options: { challenge: 'AQID' }, state: 'ST' });
    const user = await passwordStep(['totp', 'webauthn', 'recovery']);
    await user.click(screen.getByRole('button', { name: 'Use a security key' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/cancelled/i);
    expect(m.loginMfa).not.toHaveBeenCalled();
    delete (navigator as { credentials?: unknown }).credentials;
  });
});

describe('Google sign-in with two-factor authentication', () => {
  it('shows the second step from the fragment and finishes the session', async () => {
    m.loginMfa.mockResolvedValue(PAIR);
    window.history.replaceState(null, '', '/auth/google/callback#mfa_token=G1&methods=totp,recovery');
    renderAt('/auth/google/callback');
    await screen.findByRole('heading', { name: 'Two-step verification' });
    expect(window.location.hash).toBe('');
    expect(m.refresh).not.toHaveBeenCalled();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Authentication code'), '654321');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(m.loginMfa).toHaveBeenCalledWith({ mfa_token: 'G1', code: '654321' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/'));
    expect(useAuthStore.getState().refreshToken).toBe('rt');
  });

  it('explains an expired step and links back to sign in', async () => {
    m.loginMfa.mockRejectedValue(apiError(401, 'mfa_token_invalid'));
    window.history.replaceState(null, '', '/auth/google/callback#mfa_token=G1&methods=totp');
    renderAt('/auth/google/callback');
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText('Authentication code'), '654321');
    await user.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/sign in again/i);
    expect(screen.getByRole('link', { name: 'Back to sign in' })).toHaveAttribute('href', '/login');
  });
});
