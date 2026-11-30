/**
 * No-raw-literal coverage for the auth pages, /account and the legal chrome
 * (the Layout has its own in components/Layout.i18n.test.tsx).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { Login } from '@/pages/Login';
import { Signup } from '@/pages/Signup';
import { ForgotPassword } from '@/pages/ForgotPassword';
import { ResetPassword } from '@/pages/ResetPassword';
import { Setup } from '@/pages/Setup';
import { AccountSettings } from '@/pages/AccountSettings';
import { AuthGate } from '@/components/AuthGate';
import { CookieNotice } from '@/components/CookieNotice';
import { Terms } from '@/legal/Terms';
import { LegalPage } from '@/legal/LegalPage';
import { useAuthStore } from '@/state/auth';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: {
    config: mocks.config,
    getNotificationPrefs: vi.fn().mockResolvedValue({
      run_finished: true,
      run_failed: true,
      drift_alert: false,
      email_enabled: false,
    }),
  },
  setupApi: {
    status: vi.fn().mockResolvedValue({ is_bootstrapped: false, user_count: 0, workspace_count: 0 }),
  },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

const USER = { id: 'u1', email: 'ann@example.com', display_name: 'Ann Lee', is_superuser: false };

function at(path: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  localStorage.clear();
  mocks.config.mockResolvedValue({ allow_public_signup: true, email_enabled: true });
  useAuthStore.setState({ accessToken: 'a', refreshToken: 'r', user: USER as never });
});

describe('no raw literals', () => {
  it('login', async () => {
    renderPseudo(<Login />, { wrapper: at('/login') });
    await screen.findByText(pseudo('Create one'));
    expect(screen.getByText(pseudo('Back to mymlflow.com'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('login after the session expired', async () => {
    useAuthStore.setState({ sessionEnd: 'expired' });
    renderPseudo(<Login />, { wrapper: at('/login') });
    await screen.findByText(pseudo('Your session expired. Sign in again to continue.'));
    expectNoRawLiterals();
    useAuthStore.setState({ sessionEnd: null });
  });

  it('login without email or public sign-up', async () => {
    mocks.config.mockResolvedValue({ allow_public_signup: false, email_enabled: false });
    renderPseudo(<Login />, { wrapper: at('/login') });
    await screen.findByText(pseudo('Forgot your password? Ask your workspace administrator to reset it.'));
    expectNoRawLiterals();
  });

  it('signup, including the password rule and the terms sentence', async () => {
    renderPseudo(<Signup />, { wrapper: at('/signup') });
    await userEvent.type(await screen.findByLabelText(pseudo('Password')), 'short');
    await userEvent.type(screen.getByLabelText(pseudo('Confirm password')), 'other');
    expect(screen.getByText(pseudo('Passwords do not match.'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('signup closed', async () => {
    mocks.config.mockResolvedValue({ allow_public_signup: false, email_enabled: true });
    renderPseudo(<Signup />, { wrapper: at('/signup') });
    await screen.findByText(pseudo('Sign-up is closed'));
    expectNoRawLiterals();
  });

  it('forgot password, enabled and disabled', async () => {
    const { unmount } = renderPseudo(<ForgotPassword />, { wrapper: at('/forgot-password') });
    await screen.findByText(pseudo('Forgot password?'));
    expectNoRawLiterals();
    unmount();
    mocks.config.mockResolvedValue({ allow_public_signup: true, email_enabled: false });
    renderPseudo(<ForgotPassword />, { wrapper: at('/forgot-password') });
    await screen.findByText(pseudo('Reset your password'));
    expectNoRawLiterals();
  });

  it('reset password, with and without a token', async () => {
    const { unmount } = renderPseudo(<ResetPassword />, { wrapper: at('/reset-password') });
    expect(screen.getByText(pseudo('Reset link missing'))).toBeInTheDocument();
    expectNoRawLiterals();
    unmount();
    renderPseudo(<ResetPassword />, { wrapper: at('/reset-password?token=abc') });
    await userEvent.type(screen.getByLabelText(pseudo('New password')), 'short');
    expect(screen.getByText(pseudo('Use at least 10 characters.'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('setup', async () => {
    renderPseudo(<Setup />, { wrapper: at('/setup') });
    await screen.findByText(pseudo('Welcome to mymlflow'));
    expect(screen.getByText(pseudo('Create the admin account and your first workspace.'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('auth gate states', () => {
    useAuthStore.setState({ accessToken: null, refreshToken: 'r', lastRefreshError: null, refresh: () => new Promise(() => {}) } as never);
    renderPseudo(<AuthGate>child</AuthGate>, { wrapper: at('/') });
    expect(screen.getByText(pseudo('Restoring session…'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('auth gate when the server is unreachable', async () => {
    useAuthStore.setState({
      accessToken: null,
      refreshToken: 'r',
      lastRefreshError: 'network',
      refresh: () => Promise.resolve(),
    } as never);
    renderPseudo(<AuthGate>child</AuthGate>, { wrapper: at('/') });
    await screen.findByText(pseudo("Can't reach the server."));
    expect(screen.getByRole('button', { name: pseudo('Retry') })).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('account page, including the delete dialog', async () => {
    renderPseudo(<AccountSettings />, { wrapper: at('/account') });
    await screen.findByText(pseudo('Email is not set up on this server, so these preferences have no effect yet.'));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Delete my account') }));
    expectNoRawLiterals(document.body, { allow: [USER.email] });
  });

  it('cookie notice', () => {
    renderPseudo(<CookieNotice />, { wrapper: at('/login') });
    expect(screen.getByText(pseudo('Got it'))).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('legal page chrome and footer (the legal body itself stays English)', () => {
    renderPseudo(
      <LegalPage
        doc="terms"
        sections={[{ id: 's1', title: pseudo('Section'), body: <p>{pseudo('Body')}</p> }]}
      />,
      { wrapper: at('/legal/terms') },
    );
    expect(screen.getByRole('navigation', { name: pseudo('Contents') })).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: pseudo('Legal') })).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the account page offers the language picker and switches in place', async () => {
    render(<AccountSettings />, { wrapper: at('/account') });
    await userEvent.click(screen.getByRole('radio', { name: 'Español' }));
    expect(screen.getByRole('heading', { name: 'Cuenta' })).toBeInTheDocument();
    expect(screen.getByText('Se aplica en este navegador. Los documentos legales siguen en inglés.')).toBeInTheDocument();
    expect(localStorage.getItem('pycaret-lang')).toBe('es');
  });

  it('legal pages keep the English body and explain why', async () => {
    await act(() => setLanguage('es'));
    render(<Terms />, { wrapper: at('/legal/terms') });
    expect(screen.getByText(/solo está disponible en inglés/)).toBeInTheDocument();
    expect(screen.getByText(/legalmente vinculante/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Términos de uso' })).toBeInTheDocument();
    expect(screen.getByText(/These Terms of Use govern/)).toBeInTheDocument();
    expect(screen.getByText('Contenido')).toBeInTheDocument();
    await act(() => i18n.changeLanguage('en'));
    expect(screen.queryByText(/solo está disponible en inglés/)).toBeNull();
  });
});
