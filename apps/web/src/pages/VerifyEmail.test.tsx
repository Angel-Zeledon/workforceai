import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, AxiosHeaders } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { Signup } from '@/pages/Signup';
import { VerifyEmail } from '@/pages/VerifyEmail';
import { VerifiedGate } from '@/components/VerifiedGate';

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  signup: vi.fn(),
  login: vi.fn(),
  me: vi.fn(),
  verifyEmail: vi.fn(),
  resendVerification: vi.fn(),
  setTokens: vi.fn(),
  signOut: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: {
    config: mocks.config,
    signup: mocks.signup,
    login: mocks.login,
    me: mocks.me,
    verifyEmail: mocks.verifyEmail,
    resendVerification: mocks.resendVerification,
    logout: vi.fn(),
  },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));
vi.mock('@/state/auth', () => ({
  useAuthStore: Object.assign(
    (sel: (s: { setTokens: unknown }) => unknown) => sel({ setTokens: mocks.setTokens }),
    { getState: () => ({ refreshToken: null, clear: vi.fn() }) },
  ),
}));
vi.mock('@/state/session', () => ({ signOut: mocks.signOut }));

const PAIR = { access_token: 'a', refresh_token: 'r', token_type: 'bearer', expires_in: 60 };
const PW = 'correct-horse-battery';
const PENDING_USER = {
  id: 'u1',
  email: 'ada@example.com',
  display_name: null,
  is_active: true,
  is_superuser: false,
  created_at: '2026-11-21T00:00:00Z',
  email_verified_at: null,
  email_verification_pending: true,
};

function renderAt(path: string, { strict = false } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/signup" element={<Signup />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route path="/login" element={<p>login page</p>} />
          <Route
            path="/"
            element={
              <VerifiedGate>
                <p>app home</p>
              </VerifiedGate>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
  return render(strict ? <StrictMode>{tree}</StrictMode> : tree);
}

function axiosError(status: number, headers: Record<string, string> = {}) {
  const config = { headers: new AxiosHeaders() } as InternalAxiosRequestConfig;
  return new AxiosError('fail', String(status), config, null, {
    status,
    statusText: '',
    data: { detail: 'too many requests, try again later' },
    headers,
    config,
  });
}

async function fillSignup(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText('Email'), 'ada@example.com');
  await user.type(screen.getByLabelText('Password'), PW);
  await user.type(screen.getByLabelText('Confirm password'), PW);
  await user.click(screen.getByRole('checkbox'));
  await user.click(screen.getByRole('button', { name: 'Create account' }));
}

describe('email verification (web)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.config.mockResolvedValue({
      allow_public_signup: true,
      terms_version: 'v1',
      email_enabled: true,
      email_verification_required: true,
    });
  });
  afterEach(() => vi.useRealTimers());

  it('signs in after a pending sign-up so the verify screen can take over', async () => {
    mocks.signup.mockResolvedValue({ detail: 'check', verification_required: true });
    mocks.login.mockResolvedValue(PAIR);
    const user = userEvent.setup();
    renderAt('/signup');
    await fillSignup(user);
    await waitFor(() => expect(mocks.setTokens).toHaveBeenCalledWith(PAIR));
    expect(mocks.login).toHaveBeenCalledWith({ email: 'ada@example.com', password: PW });
  });

  it('shows "check your inbox" when the follow-up sign-in fails', async () => {
    mocks.signup.mockResolvedValue({ detail: 'check', verification_required: true });
    mocks.login.mockRejectedValue(axiosError(401));
    const user = userEvent.setup();
    renderAt('/signup');
    await fillSignup(user);
    expect(await screen.findByRole('heading', { name: 'Check your inbox' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/login');
    expect(mocks.setTokens).not.toHaveBeenCalled();
  });

  it('keeps the old flow when the server returns tokens', async () => {
    mocks.signup.mockResolvedValue(PAIR);
    const user = userEvent.setup();
    renderAt('/signup');
    await fillSignup(user);
    await waitFor(() => expect(mocks.setTokens).toHaveBeenCalledWith(PAIR));
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it('gates an unverified user to the verify screen', async () => {
    mocks.me.mockResolvedValue(PENDING_USER);
    renderAt('/');
    expect(await screen.findByRole('heading', { name: 'Check your inbox' })).toBeInTheDocument();
    expect(screen.getByText(/ada@example\.com/)).toBeInTheDocument();
    expect(screen.queryByText('app home')).toBeNull();
  });

  it('lets a verified user through', async () => {
    mocks.me.mockResolvedValue({ ...PENDING_USER, email_verification_pending: false });
    renderAt('/');
    expect(await screen.findByText('app home')).toBeInTheDocument();
  });

  it('resend starts a cooldown', async () => {
    mocks.me.mockResolvedValue(PENDING_USER);
    mocks.resendVerification.mockResolvedValue({ detail: 'ok' });
    const user = userEvent.setup();
    renderAt('/');
    await user.click(await screen.findByRole('button', { name: 'Resend email' }));
    expect(await screen.findByRole('button', { name: /Resend in 60 s/ })).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/new link is on its way/i);
    expect(mocks.resendVerification).toHaveBeenCalledTimes(1);
  });

  it('a 429 on resend waits for Retry-After', async () => {
    mocks.me.mockResolvedValue(PENDING_USER);
    mocks.resendVerification.mockRejectedValue(axiosError(429, { 'retry-after': '120' }));
    const user = userEvent.setup();
    renderAt('/');
    await user.click(await screen.findByRole('button', { name: 'Resend email' }));
    expect(await screen.findByRole('button', { name: /Resend in 120 s/ })).toBeDisabled();
  });

  it('cooldown counts down and re-enables the button', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.me.mockResolvedValue(PENDING_USER);
    mocks.resendVerification.mockResolvedValue({ detail: 'ok' });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderAt('/');
    await user.click(await screen.findByRole('button', { name: 'Resend email' }));
    await screen.findByRole('button', { name: /Resend in 60 s/ });
    for (let i = 0; i < 60; i++) {
      await act(async () => {
        vi.advanceTimersByTime(1000);
      });
    }
    expect(screen.getByRole('button', { name: 'Resend email' })).toBeEnabled();
  });

  it('verify link redeems the token once and lands in the app', async () => {
    mocks.verifyEmail.mockResolvedValue({ verified: true });
    mocks.me.mockResolvedValue({ ...PENDING_USER, email_verification_pending: false });
    renderAt('/verify-email?token=tok-123', { strict: true });
    expect(await screen.findByText('app home')).toBeInTheDocument();
    expect(mocks.verifyEmail).toHaveBeenCalledTimes(1);
    expect(mocks.verifyEmail).toHaveBeenCalledWith('tok-123');
  });

  it('an invalid link explains and offers a new one', async () => {
    mocks.verifyEmail.mockRejectedValue(axiosError(400));
    renderAt('/verify-email?token=bad');
    expect(await screen.findByRole('heading', { name: "This link doesn't work" })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resend email' })).toBeInTheDocument();
  });

  it('a missing token says so', async () => {
    renderAt('/verify-email');
    expect(
      await screen.findByRole('heading', { name: 'Verification link missing' }),
    ).toBeInTheDocument();
    expect(mocks.verifyEmail).not.toHaveBeenCalled();
  });
});
