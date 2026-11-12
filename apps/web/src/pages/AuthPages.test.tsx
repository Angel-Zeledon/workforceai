import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Login } from '@/pages/Login';
import { Signup } from '@/pages/Signup';
import { Terms } from '@/legal/Terms';
import { Privacy } from '@/legal/Privacy';
import { Cookies } from '@/legal/Cookies';
import { CookieNotice } from '@/components/CookieNotice';

function App() {
  return (
    <>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />
        <Route path="/legal/terms" element={<Terms />} />
        <Route path="/legal/privacy" element={<Privacy />} />
        <Route path="/legal/cookies" element={<Cookies />} />
      </Routes>
      <CookieNotice />
    </>
  );
}

const mocks = vi.hoisted(() => ({
  config: vi.fn(),
  signup: vi.fn(),
  setTokens: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: mocks.config, signup: mocks.signup, login: vi.fn() },
  setupApi: {
    status: vi.fn().mockResolvedValue({
      is_bootstrapped: true,
      user_count: 1,
      workspace_count: 1,
    }),
  },
}));
vi.mock('@/components/NetworkAnimation', () => ({
  NetworkAnimation: () => null,
}));
vi.mock('@/state/auth', () => ({
  useAuthStore: (sel: (s: { setTokens: unknown }) => unknown) =>
    sel({ setTokens: mocks.setTokens }),
}));

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  mocks.config.mockResolvedValue({
    allow_public_signup: true,
    terms_version: '1',
  });
});

describe('login', () => {
  it('shows the signup link when enabled', async () => {
    renderAt('/login');
    expect(
      await screen.findByRole('link', { name: /create one/i }),
    ).toBeInTheDocument();
  });

  it('hides the signup link when disabled', async () => {
    mocks.config.mockResolvedValue({
      allow_public_signup: false,
      terms_version: '1',
    });
    renderAt('/login');
    await screen.findByText(/ask your workspace administrator/i);
    await waitFor(() => expect(mocks.config).toHaveBeenCalled());
    expect(screen.queryByRole('link', { name: /create one/i })).toBeNull();
  });
});

describe('signup', () => {
  async function fill(
    user: ReturnType<typeof userEvent.setup>,
    confirm: string,
  ) {
    await screen.findByRole('heading', { name: /create your account/i });
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'longenough123');
    await user.type(screen.getByLabelText('Confirm password'), confirm);
  }

  it('flags a password mismatch and keeps submit disabled', async () => {
    const user = userEvent.setup();
    renderAt('/signup');
    await fill(user, 'different');
    expect(screen.getByText(/do not match/i)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox'));
    expect(
      screen.getByRole('button', { name: 'Create account' }),
    ).toBeDisabled();
  });

  it('requires the terms checkbox', async () => {
    const user = userEvent.setup();
    renderAt('/signup');
    await fill(user, 'longenough123');
    expect(
      screen.getByRole('button', { name: 'Create account' }),
    ).toBeDisabled();
  });

  it('submits and stores tokens', async () => {
    const pair = {
      access_token: 'A',
      refresh_token: 'R',
      token_type: 'bearer',
      expires_in: 1,
    };
    mocks.signup.mockResolvedValue(pair);
    const user = userEvent.setup();
    renderAt('/signup');
    await fill(user, 'longenough123');
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Create account' }));
    await waitFor(() => expect(mocks.setTokens).toHaveBeenCalledWith(pair));
    expect(mocks.signup).toHaveBeenCalledWith(
      expect.objectContaining({ email: 'a@b.co', accept_terms: true }),
    );
  });

  it('shows a notice when signup is disabled', async () => {
    mocks.config.mockResolvedValue({
      allow_public_signup: false,
      terms_version: '1',
    });
    renderAt('/signup');
    expect(await screen.findByText(/sign-up is closed/i)).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: /back to sign in/i }),
    ).toBeInTheDocument();
  });
});

describe('legal pages and cookie notice', () => {
  it.each(['terms', 'privacy', 'cookies'])(
    'renders /legal/%s with the template callout',
    (p) => {
      renderAt(`/legal/${p}`);
      expect(
        screen.getByText(/have this reviewed by legal counsel/i),
      ).toBeInTheDocument();
      expect(screen.getAllByText(/\[Operator name\]/).length).toBeGreaterThan(
        0,
      );
      expect(
        screen.queryByRole('region', { name: /storage notice/i }),
      ).toBeNull();
    },
  );

  it('dismiss persists', async () => {
    const user = userEvent.setup();
    const { unmount } = renderAt('/login');
    await user.click(await screen.findByRole('button', { name: 'Got it' }));
    expect(localStorage.getItem('pycaret.cookieNotice.dismissed')).toBe('1');
    unmount();
    renderAt('/login');
    await screen.findByText(/ask your workspace administrator/i);
    expect(screen.queryByRole('button', { name: 'Got it' })).toBeNull();
  });
});
