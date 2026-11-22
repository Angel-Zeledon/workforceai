import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Login } from '@/pages/Login';
import { Signup } from '@/pages/Signup';
import { GoogleCallback } from '@/pages/GoogleCallback';
import { useAuthStore } from '@/state/auth';

const mocks = vi.hoisted(() => ({ config: vi.fn(), refresh: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: mocks.config, refresh: mocks.refresh, login: vi.fn(), signup: vi.fn() },
}));
vi.mock('@/components/NetworkAnimation', () => ({ NetworkAnimation: () => null }));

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
          <Route path="/signup" element={<Signup />} />
          <Route path="/auth/google/callback" element={<GoogleCallback />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  window.history.replaceState(null, '', '/');
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null, sessionEnd: null });
  mocks.config.mockResolvedValue({
    allow_public_signup: true,
    terms_version: '1',
    google_enabled: true,
  });
});

describe('Continue with Google', () => {
  it('is hidden when the server has Google off', async () => {
    mocks.config.mockResolvedValue({ allow_public_signup: true, terms_version: '1' });
    renderAt('/login');
    await screen.findByRole('link', { name: /create one/i });
    expect(screen.queryByRole('link', { name: /continue with google/i })).toBeNull();
  });

  it('links to the API start route from Login and Signup', async () => {
    const { unmount } = renderAt('/login');
    const login = await screen.findByRole('link', { name: /continue with google/i });
    expect(login).toHaveAttribute('href', '/api/v1/auth/google/start?intent=login&terms=true');
    unmount();
    renderAt('/signup');
    const signup = await screen.findByRole('link', { name: /continue with google/i });
    expect(signup).toHaveAttribute('href', '/api/v1/auth/google/start?intent=signup&terms=true');
  });

  it('shows a localized message for a google_error', async () => {
    renderAt('/login?google_error=signup_disabled');
    expect(await screen.findByRole('alert')).toHaveTextContent(/ask your administrator/i);
  });

  it('falls back to a generic message for an unknown code', async () => {
    renderAt('/login?google_error=weird');
    expect(await screen.findByRole('alert')).toHaveTextContent(/google sign-in failed/i);
  });
});

describe('Google callback page', () => {
  it('redeems the fragment token once, scrubs the URL and signs in', async () => {
    window.history.replaceState(null, '', '/auth/google/callback#rt=REFRESH');
    mocks.refresh.mockResolvedValue({
      access_token: 'A',
      refresh_token: 'R2',
      token_type: 'bearer',
      expires_in: 3600,
    });
    renderAt('/auth/google/callback');
    await waitFor(() => expect(useAuthStore.getState().accessToken).toBe('A'));
    expect(mocks.refresh).toHaveBeenCalledTimes(1);
    expect(mocks.refresh).toHaveBeenCalledWith('REFRESH');
    expect(window.location.hash).toBe('');
    expect(await screen.findByTestId('where')).toHaveTextContent('/');
  });

  it('shows an error with a way back when there is no token', async () => {
    renderAt('/auth/google/callback');
    expect(await screen.findByRole('alert')).toHaveTextContent(/did not complete/i);
    expect(screen.getByRole('link', { name: /back to sign in/i })).toBeInTheDocument();
    expect(mocks.refresh).not.toHaveBeenCalled();
  });
});
