import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuthStore } from '@/state/auth';
import { signOut } from './session';

const m = vi.hoisted(() => ({ logout: vi.fn(), logoutSso: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  authApi: {
    logout: (rt: string) => m.logout(rt),
    logoutSso: (rt: string) => m.logoutSso(rt),
  },
}));

const assign = vi.fn();
const realLocation = window.location;

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ accessToken: 'at', refreshToken: 'rt' });
  Object.defineProperty(window, 'location', { configurable: true, value: { ...realLocation, assign } });
});

afterEach(() => {
  Object.defineProperty(window, 'location', { configurable: true, value: realLocation });
});

describe('signOut', () => {
  it('signs out through /auth/logout/sso and goes to the identity provider when it answers a URL', async () => {
    m.logoutSso.mockResolvedValue({ redirect_url: 'https://idp.example.com/slo?SAMLRequest=x' });
    await signOut();
    expect(m.logoutSso).toHaveBeenCalledWith('rt');
    expect(m.logout).not.toHaveBeenCalled();
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(assign).toHaveBeenCalledWith('https://idp.example.com/slo?SAMLRequest=x');
  });

  it('stays in the app when there is no identity provider logout', async () => {
    m.logoutSso.mockResolvedValue({ redirect_url: null });
    await signOut();
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(assign).not.toHaveBeenCalled();
  });

  it('falls back to /auth/logout when the SSO sign-out fails', async () => {
    m.logoutSso.mockRejectedValue(new Error('404'));
    m.logout.mockResolvedValue(undefined);
    await signOut();
    expect(m.logout).toHaveBeenCalledWith('rt');
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(assign).not.toHaveBeenCalled();
  });

  it('still signs out locally when both calls fail', async () => {
    m.logoutSso.mockRejectedValue(new Error('offline'));
    m.logout.mockRejectedValue(new Error('offline'));
    await signOut();
    expect(useAuthStore.getState().accessToken).toBeNull();
  });
});
