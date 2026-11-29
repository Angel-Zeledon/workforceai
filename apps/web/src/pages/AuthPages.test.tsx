import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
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

  const httpError = (status: number, data: unknown) => {
    const config = { headers: {} } as InternalAxiosRequestConfig;
    return new AxiosError('failed', 'ERR_BAD_REQUEST', config, null, {
      data,
      status,
      statusText: '',
      headers: {},
      config,
    });
  };

  async function submit(user: ReturnType<typeof userEvent.setup>) {
    await fill(user, 'longenough123');
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: 'Create account' }));
  }

  it('shows 409 email-exists', async () => {
    mocks.signup.mockRejectedValue(
      httpError(409, { detail: 'Email already registered' }),
    );
    const user = userEvent.setup();
    renderAt('/signup');
    await submit(user);
    expect(
      await screen.findByText(/Email already registered/),
    ).toBeInTheDocument();
  });

  it('shows 403 signup-disabled', async () => {
    mocks.signup.mockRejectedValue(
      httpError(403, { detail: 'Public sign-up is disabled' }),
    );
    const user = userEvent.setup();
    renderAt('/signup');
    await submit(user);
    expect(
      await screen.findByText(/Public sign-up is disabled/),
    ).toBeInTheDocument();
  });

  it('renders a 422 array detail as readable text', async () => {
    mocks.signup.mockRejectedValue(
      httpError(422, {
        detail: [
          { loc: ['body', 'email'], msg: 'value is not a valid email address' },
        ],
      }),
    );
    const user = userEvent.setup();
    renderAt('/signup');
    await submit(user);
    expect(
      await screen.findByText(/Email doesn't look like an email address/),
    ).toBeInTheDocument();
  });

  it('disables submit for a short password', async () => {
    const user = userEvent.setup();
    renderAt('/signup');
    await screen.findByRole('heading', { name: /create your account/i });
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    await user.type(screen.getByLabelText('Password'), 'short');
    await user.type(screen.getByLabelText('Confirm password'), 'short');
    await user.click(screen.getByRole('checkbox'));
    expect(
      screen.getByRole('button', { name: 'Create account' }),
    ).toBeDisabled();
  });

  it('blocks passwords over 72 bytes', async () => {
    const user = userEvent.setup();
    renderAt('/signup');
    await screen.findByRole('heading', { name: /create your account/i });
    const long = 'x'.repeat(73);
    await user.type(screen.getByLabelText('Email'), 'a@b.co');
    // Paste rather than type 146 keystrokes: typing runs close to the 5 s
    // test timeout on a loaded machine.
    await user.click(screen.getByLabelText('Password'));
    await user.paste(long);
    await user.click(screen.getByLabelText('Confirm password'));
    await user.paste(long);
    await user.click(screen.getByRole('checkbox'));
    expect(screen.getByText(/at most 72 bytes/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Create account' }),
    ).toBeDisabled();
  });

  it('omits display_name when blank and toggles terms via label text', async () => {
    mocks.signup.mockResolvedValue({
      access_token: 'A',
      refresh_token: 'R',
      token_type: 'bearer',
      expires_in: 1,
    });
    const user = userEvent.setup();
    renderAt('/signup');
    await fill(user, 'longenough123');
    await user.click(screen.getByText(/i agree to the/i));
    expect(screen.getByRole('checkbox')).toHaveAttribute(
      'aria-checked',
      'true',
    );
    await user.click(screen.getByRole('button', { name: 'Create account' }));
    await waitFor(() => expect(mocks.signup).toHaveBeenCalled());
    expect(mocks.signup.mock.calls[0]![0]).not.toHaveProperty(
      'display_name',
      'x',
    );
    expect(mocks.signup.mock.calls[0]![0].display_name).toBeUndefined();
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

  it('is a bottom bar with a spacer at every width, so it never covers page buttons', async () => {
    renderAt('/login');
    const region = await screen.findByRole('region', { name: /storage notice/i });
    expect(region).toHaveClass('inset-x-0', 'bottom-0');
    expect(region.className).not.toMatch(/md:right-4|md:bottom-4/);
    const spacer = screen.getByTestId('cookie-notice-spacer');
    expect(spacer).not.toHaveClass('md:hidden');
  });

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
