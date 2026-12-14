/**
 * Authentication state. Single source of truth for tokens + the current user.
 *
 * Persistence: we keep the refresh token in localStorage so a page reload
 * doesn't kick the user back to /login. Access token lives in memory only;
 * a refresh restores it from the refresh token on every reload.
 *
 * This file is imported by the axios interceptor in src/api/client.ts, so it
 * must not import from there (would circular).
 */

import axios from 'axios';
import { create } from 'zustand';
import type { TokenPair, User } from '@/api/types';

/** localStorage key holding the refresh token (shared by every tab). */
export const REFRESH_KEY = 'pycaret.refresh_token';

/**
 * Why the last session ended, so the UI can explain it:
 * - `signedOut`: the user pressed Sign out (or deleted the account).
 * - `expired`: the refresh token was rejected (401/400/403).
 * - `remote`: another tab signed out.
 * - `demoExpired`: a temporary demo account reached its end (401 `demo_expired`).
 */
export type SessionEnd = 'signedOut' | 'expired' | 'remote' | 'demoExpired';

/** `detail.code` the API answers once a demo account has ended. */
export const DEMO_EXPIRED_CODE = 'demo_expired';

/** True when an axios-like error carries the API's `demo_expired` code. */
export function isDemoExpired(err: unknown): boolean {
  const data = (err as { response?: { data?: { detail?: unknown } } } | null)?.response?.data;
  const detail = data?.detail as { code?: unknown } | undefined;
  return !!detail && typeof detail === 'object' && detail.code === DEMO_EXPIRED_CODE;
}

type AuthState = {
  accessToken: string | null;
  refreshToken: string | null;
  user: User | null;
  // setTokens is the only legit way to mutate token state.
  setTokens: (pair: TokenPair) => void;
  setUser: (u: User | null) => void;
  /** Drop the session in this tab (and in storage, so every tab). */
  clear: (reason?: SessionEnd) => void;
  /** Why the last session ended; null while signed in or never signed in. */
  sessionEnd: SessionEnd | null;
  /** Message of the last non-auth refresh failure (network/5xx), else null. */
  lastRefreshError: string | null;
  /** Returns true if refresh succeeded. */
  refresh: () => Promise<boolean>;
};

/**
 * Refresh tokens rotate on use server-side, so two concurrent refreshes with
 * the same token make the second one 401 and log the user out. Every caller
 * (AuthGate bootstrap incl. StrictMode double effects, the 401 interceptor)
 * must share one in-flight promise.
 *
 * `generation` bumps on every setTokens()/clear() so a flight that started
 * before a logout/login is never joined and never applies its result.
 */
let inFlightRefresh: Promise<boolean> | null = null;
let generation = 0;

function invalidateFlight(): void {
  generation += 1;
  inFlightRefresh = null;
}

/** HTTP statuses from /auth/refresh that mean "this token is genuinely dead". */
const AUTH_REJECTIONS = new Set([400, 401, 403]);

function readStoredRefreshToken(): string | null {
  try {
    return localStorage.getItem(REFRESH_KEY);
  } catch {
    return null;
  }
}

export const useAuthStore = create<AuthState>((set, get) => ({
  accessToken: null,
  refreshToken: readStoredRefreshToken(),
  user: null,
  lastRefreshError: null,
  sessionEnd: null,

  setTokens: (pair) => {
    invalidateFlight();
    localStorage.setItem(REFRESH_KEY, pair.refresh_token);
    set({
      accessToken: pair.access_token,
      refreshToken: pair.refresh_token,
      lastRefreshError: null,
      sessionEnd: null,
    });
  },

  setUser: (u) => set({ user: u }),

  clear: (reason = 'signedOut') => {
    invalidateFlight();
    try {
      localStorage.removeItem(REFRESH_KEY);
    } catch {
      /* storage unavailable: the in-memory session is still dropped */
    }
    set({
      accessToken: null,
      refreshToken: null,
      user: null,
      lastRefreshError: null,
      sessionEnd: reason,
    });
  },

  refresh: () => {
    if (inFlightRefresh) return inFlightRefresh;
    // Another tab may have rotated the token since we loaded: prefer storage.
    const token = readStoredRefreshToken() ?? get().refreshToken;
    if (!token) return Promise.resolve(false);
    if (token !== get().refreshToken) set({ refreshToken: token });

    set({ lastRefreshError: null });
    const myGen = generation;
    const flight: Promise<boolean> = (async () => {
      let sent = token;
      // At most one extra attempt, when another tab rotated the token under us.
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          // Bare axios call to avoid interceptor recursion on /auth/refresh.
          const { data } = await axios.post<TokenPair>(
            '/api/v1/auth/refresh',
            { refresh_token: sent },
            { timeout: 10_000 },
          );
          // Logout / re-login during the flight: don't resurrect or overwrite.
          if (generation !== myGen || get().refreshToken !== sent) return false;
          get().setTokens(data);
          return true;
        } catch (err) {
          if (generation !== myGen || get().refreshToken !== sent) return false;
          const status = axios.isAxiosError(err)
            ? err.response?.status
            : (err as { response?: { status?: number } })?.response?.status;
          if (status === undefined || !AUTH_REJECTIONS.has(status)) {
            // Network error / timeout / 5xx: keep the session, surface the error.
            set({ lastRefreshError: err instanceof Error ? err.message : String(err) });
            return false;
          }
          if (isDemoExpired(err)) {
            get().clear('demoExpired');
            return false;
          }
          const latest = readStoredRefreshToken();
          if (attempt === 0 && latest && latest !== sent) {
            sent = latest;
            set({ refreshToken: latest });
            continue;
          }
          get().clear('expired');
          return false;
        }
      }
      return false;
    })().finally(() => {
      if (inFlightRefresh === flight) inFlightRefresh = null;
    });
    inFlightRefresh = flight;
    return flight;
  },
}));

/**
 * Cross-tab sync. `storage` fires in every *other* tab of the origin:
 * - refresh token removed (Sign out / expiry elsewhere, or storage cleared):
 *   drop this tab's session too, so it lands on /login;
 * - a token appears while this tab is signed out (sign-in elsewhere): adopt
 *   it, so the next gate render restores the session.
 * A rotation while signed in needs nothing: `refresh()` reads storage first.
 */
export function handleAuthStorageEvent(e: Pick<StorageEvent, 'key' | 'newValue'>): void {
  if (e.key !== null && e.key !== REFRESH_KEY) return;
  const next = e.key === null ? null : e.newValue;
  const s = useAuthStore.getState();
  if (next === null) {
    if (!s.accessToken && !s.refreshToken) return;
    invalidateFlight();
    useAuthStore.setState({
      accessToken: null,
      refreshToken: null,
      user: null,
      lastRefreshError: null,
      sessionEnd: 'remote',
    });
    return;
  }
  if (!s.accessToken && !s.refreshToken) {
    useAuthStore.setState({ refreshToken: next, lastRefreshError: null });
  }
}

/** Listen for sign-in/out in other tabs. Returns the unsubscribe function. */
export function installAuthStorageSync(target: Window = window): () => void {
  const onStorage = (e: StorageEvent) => handleAuthStorageEvent(e);
  target.addEventListener('storage', onStorage);
  return () => target.removeEventListener('storage', onStorage);
}

/** True once the bootstrap + `me` resolution has completed (used by router). */
export function isAuthenticated(): boolean {
  return useAuthStore.getState().accessToken !== null;
}
