import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ForgotPassword } from '@/pages/ForgotPassword';
import { ResetPassword } from '@/pages/ResetPassword';
import { Login } from '@/pages/Login';

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: {
    config: mocks.config,
    forgotPassword: mocks.forgotPassword,
    resetPassword: mocks.resetPassword,
    login: vi.fn(),
  },
  setupApi: {
    status: vi.fn().mockResolvedValue({ is_bootstrapped: true, user_count: 1, workspace_count: 1 }),
  },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));
vi.mock('@/state/auth', () => ({
  useAuthStore: (sel: (s: { setTokens: unknown }) => unknown) => sel({ setTokens: vi.fn() }),
}));

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const baseConfig = { allow_public_signup: false, terms_version: 'v1' };
const GOOD = 'another-long-passphrase';

describe('email pages', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.config.mockResolvedValue({ ...baseConfig, email_enabled: true });
  });

  it('Login shows the forgot-password link only when email is enabled', async () => {
    renderAt('/login');
    expect(await screen.findByRole('link', { name: 'Forgot password?' })).toHaveAttribute(
      'href',
      '/forgot-password',
    );
  });

  it('Login hides the link when email is disabled', async () => {
    mocks.config.mockResolvedValue({ ...baseConfig, email_enabled: false });
    renderAt('/login');
    await screen.findByText(/ask your workspace administrator/i);
    expect(screen.queryByRole('link', { name: 'Forgot password?' })).toBeNull();
  });

  it('forgot-password shows the generic confirmation', async () => {
    mocks.forgotPassword.mockResolvedValue({ detail: 'ok' });
    const user = userEvent.setup();
    renderAt('/forgot-password');
    await user.type(await screen.findByLabelText('Email'), 'ada@example.com');
    await user.click(screen.getByRole('button', { name: 'Send reset link' }));
    await waitFor(() => expect(mocks.forgotPassword).toHaveBeenCalledWith('ada@example.com'));
    expect(await screen.findByRole('status')).toHaveTextContent(/if an account exists/i);
  });

  it('forgot-password explains when email is disabled', async () => {
    mocks.config.mockResolvedValue({ ...baseConfig, email_enabled: false });
    renderAt('/forgot-password');
    expect(await screen.findByText(/email is not set up/i)).toBeInTheDocument();
  });

  it('reset-password submits the token and new password', async () => {
    mocks.resetPassword.mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderAt('/reset-password?token=abc123');
    await user.type(screen.getByLabelText('New password'), GOOD);
    await user.type(screen.getByLabelText('Confirm new password'), GOOD);
    await user.click(screen.getByRole('button', { name: 'Set new password' }));
    await waitFor(() =>
      expect(mocks.resetPassword).toHaveBeenCalledWith({ token: 'abc123', new_password: GOOD }),
    );
    expect(await screen.findByText('Password updated')).toBeInTheDocument();
  });

  it('reset-password blocks mismatched passwords', async () => {
    const user = userEvent.setup();
    renderAt('/reset-password?token=abc123');
    await user.type(screen.getByLabelText('New password'), GOOD);
    await user.type(screen.getByLabelText('Confirm new password'), 'different-passphrase');
    expect(screen.getByText('Passwords do not match.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Set new password' })).toBeDisabled();
  });

  it('reset-password surfaces an expired link error', async () => {
    mocks.resetPassword.mockRejectedValue(new Error('this reset link is invalid or expired'));
    const user = userEvent.setup();
    renderAt('/reset-password?token=abc123');
    await user.type(screen.getByLabelText('New password'), GOOD);
    await user.type(screen.getByLabelText('Confirm new password'), GOOD);
    await user.click(screen.getByRole('button', { name: 'Set new password' }));
    expect(await screen.findByText(/invalid or expired/i)).toBeInTheDocument();
  });

  it('reset-password without a token points to a new request', () => {
    renderAt('/reset-password');
    expect(screen.getByText('Reset link missing')).toBeInTheDocument();
  });
});
