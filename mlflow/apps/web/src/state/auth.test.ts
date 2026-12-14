import axios from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { REFRESH_KEY, handleAuthStorageEvent, installAuthStorageSync, useAuthStore } from './auth';

function reset() {
  localStorage.clear();
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: null });
}

describe('auth store', () => {
  beforeEach(reset);

  it('persists refresh token to localStorage and clears on sign-out', () => {
    useAuthStore.getState().setTokens({
      access_token: 'A',
      refresh_token: 'R',
      token_type: 'bearer',
      expires_in: 3600,
    });
    expect(useAuthStore.getState().accessToken).toBe('A');
    expect(useAuthStore.getState().refreshToken).toBe('R');
    expect(localStorage.getItem('pycaret.refresh_token')).toBe('R');

    useAuthStore.getState().clear();
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(localStorage.getItem('pycaret.refresh_token')).toBeNull();
  });

  it('returns false from refresh() when no refresh token is present', async () => {
    const ok = await useAuthStore.getState().refresh();
    expect(ok).toBe(false);
  });
});

describe('session end reasons and cross-tab sync', () => {
  beforeEach(() => {
    reset();
    useAuthStore.setState({ sessionEnd: null, lastRefreshError: null });
  });
  afterEach(() => vi.restoreAllMocks());

  const pair = { access_token: 'A', refresh_token: 'R', token_type: 'bearer' as const, expires_in: 3600 };

  it('clear() records why the session ended; setTokens() resets it', () => {
    useAuthStore.getState().setTokens(pair);
    useAuthStore.getState().clear('expired');
    expect(useAuthStore.getState().sessionEnd).toBe('expired');
    useAuthStore.getState().setTokens(pair);
    expect(useAuthStore.getState().sessionEnd).toBeNull();
    useAuthStore.getState().clear();
    expect(useAuthStore.getState().sessionEnd).toBe('signedOut');
  });

  it('a rejected refresh ends the session as expired', async () => {
    vi.spyOn(axios, 'post').mockRejectedValue(
      Object.assign(new Error('401'), { response: { status: 401 } }),
    );
    localStorage.setItem(REFRESH_KEY, 'R1');
    useAuthStore.setState({ refreshToken: 'R1' });
    expect(await useAuthStore.getState().refresh()).toBe(false);
    expect(useAuthStore.getState().sessionEnd).toBe('expired');
  });

  it('another tab removing the token signs this tab out (remote)', () => {
    useAuthStore.getState().setTokens(pair);
    localStorage.removeItem(REFRESH_KEY);
    handleAuthStorageEvent({ key: REFRESH_KEY, newValue: null });
    const s = useAuthStore.getState();
    expect(s.accessToken).toBeNull();
    expect(s.refreshToken).toBeNull();
    expect(s.sessionEnd).toBe('remote');
  });

  it('localStorage.clear() in another tab (key null) also signs out', () => {
    useAuthStore.getState().setTokens(pair);
    handleAuthStorageEvent({ key: null, newValue: null });
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it('ignores unrelated keys and rotations while signed in', () => {
    useAuthStore.getState().setTokens(pair);
    handleAuthStorageEvent({ key: 'pycaret-lang', newValue: null });
    handleAuthStorageEvent({ key: REFRESH_KEY, newValue: 'R-rotated' });
    expect(useAuthStore.getState().accessToken).toBe('A');
    expect(useAuthStore.getState().refreshToken).toBe('R');
  });

  it('adopts a token from a sign-in elsewhere while signed out', () => {
    handleAuthStorageEvent({ key: REFRESH_KEY, newValue: 'R-other' });
    expect(useAuthStore.getState().refreshToken).toBe('R-other');
    expect(useAuthStore.getState().accessToken).toBeNull();
  });

  it('a removal while already signed out changes nothing', () => {
    handleAuthStorageEvent({ key: REFRESH_KEY, newValue: null });
    expect(useAuthStore.getState().sessionEnd).toBeNull();
  });

  it('installAuthStorageSync listens to window storage events and unsubscribes', () => {
    const stop = installAuthStorageSync();
    useAuthStore.getState().setTokens(pair);
    window.dispatchEvent(new StorageEvent('storage', { key: REFRESH_KEY, newValue: null }));
    expect(useAuthStore.getState().sessionEnd).toBe('remote');
    stop();
    useAuthStore.getState().setTokens(pair);
    window.dispatchEvent(new StorageEvent('storage', { key: REFRESH_KEY, newValue: null }));
    expect(useAuthStore.getState().accessToken).toBe('A');
  });
});
