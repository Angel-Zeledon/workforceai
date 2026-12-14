import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';
import { StrictMode } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AuthGate } from './AuthGate';
import { useAuthStore } from '@/state/auth';

function reset() {
  useAuthStore.getState().clear();
  localStorage.clear();
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null });
}

function setup(initialPath = '/') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route
          path="/"
          element={
            <AuthGate>
              <div>HOME</div>
            </AuthGate>
          }
        />
        <Route path="/login" element={<div>LOGIN</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('<AuthGate>', () => {
  beforeEach(reset);

  it('redirects to /login when no tokens are present', () => {
    setup('/');
    expect(screen.getByText('LOGIN')).toBeInTheDocument();
    expect(screen.queryByText('HOME')).not.toBeInTheDocument();
  });

  it('renders children when an access token is present', () => {
    useAuthStore.setState({ accessToken: 'valid', refreshToken: null });
    setup('/');
    expect(screen.getByText('HOME')).toBeInTheDocument();
  });
});

describe('<AuthGate> under StrictMode', () => {
  beforeEach(reset);
  afterEach(() => vi.restoreAllMocks());

  it('performs exactly one refresh on mount and renders children', async () => {
    useAuthStore.setState({ accessToken: null, refreshToken: 'R1' });
    const post = vi.spyOn(axios, 'post').mockResolvedValue({
      data: { access_token: 'A2', refresh_token: 'R2', token_type: 'bearer', expires_in: 3600 },
    });
    render(
      <StrictMode>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route path="/" element={<AuthGate><div>HOME</div></AuthGate>} />
            <Route path="/login" element={<div>LOGIN</div>} />
          </Routes>
        </MemoryRouter>
      </StrictMode>,
    );
    expect(await screen.findByText('HOME')).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it('redirects to /login when the refresh genuinely fails', async () => {
    useAuthStore.setState({ accessToken: null, refreshToken: 'R1' });
    vi.spyOn(axios, 'post').mockRejectedValue(Object.assign(new Error('401'), { response: { status: 401 } }));
    setup('/');
    expect(await screen.findByText('LOGIN')).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBeNull();
  });
});

describe('<AuthGate> offline', () => {
  beforeEach(reset);
  afterEach(() => vi.restoreAllMocks());

  it('shows a retry prompt (not /login) on a network failure, and recovers on retry', async () => {
    useAuthStore.setState({ accessToken: null, refreshToken: 'R1' });
    localStorage.setItem('pycaret.refresh_token', 'R1');
    const post = vi
      .spyOn(axios, 'post')
      .mockRejectedValueOnce(new Error('Network Error'))
      .mockResolvedValueOnce({
        data: { access_token: 'A2', refresh_token: 'R2', token_type: 'bearer', expires_in: 3600 },
      });
    setup('/');
    expect(await screen.findByText(/can't reach the server/i)).toBeInTheDocument();
    expect(screen.queryByText('LOGIN')).not.toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBe('R1');
    fireEvent.click(screen.getByRole('button', { name: /retry/i }));
    expect(await screen.findByText('HOME')).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(2);
    expect(useAuthStore.getState().lastRefreshError).toBeNull();
  });

  it('offers Sign out, which clears the session and goes to /login', async () => {
    useAuthStore.setState({ accessToken: null, refreshToken: 'R1' });
    localStorage.setItem('pycaret.refresh_token', 'R1');
    vi.spyOn(axios, 'post').mockRejectedValue(new Error('Network Error'));
    setup('/');
    fireEvent.click(await screen.findByRole('button', { name: /sign out/i }));
    expect(await screen.findByText('LOGIN')).toBeInTheDocument();
    expect(useAuthStore.getState().refreshToken).toBeNull();
  });

  it('clear() resets lastRefreshError', () => {
    useAuthStore.setState({ lastRefreshError: 'boom' });
    useAuthStore.getState().clear();
    expect(useAuthStore.getState().lastRefreshError).toBeNull();
  });
});
