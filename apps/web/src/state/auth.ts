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

const REFRESH_KEY = 'pycaret.refresh_token';

type AuthState = {
  accessToken: string | null;
  refreshToken: string | null;
  user: User | null;
  // setTokens is the only legit way to mutate token state.
  setTokens: (pair: TokenPair) => void;
  setUser: (u: User | null) => void;
  clear: () => void;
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

  setTokens: (pair) => {
    invalidateFlight();
    localStorage.setItem(REFRESH_KEY, pair.refresh_token);
    set({
      accessToken: pair.access_token,
      refreshToken: pair.refresh_token,
      lastRefreshError: null,
    });
  },

  setUser: (u) => set({ user: u }),

  clear: () => {
    invalidateFlight();
    localStorage.removeItem(REFRESH_KEY);
    set({ accessToken: null, refreshToken: null, user: null, lastRefreshError: null });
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
          const latest = readStoredRefreshToken();
          if (attempt === 0 && latest && latest !== sent) {
            sent = latest;
            set({ refreshToken: latest });
            continue;
          }
          get().clear();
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

/** True once the bootstrap + `me` resolution has completed (used by router). */
export function isAuthenticated(): boolean {
  return useAuthStore.getState().accessToken !== null;
}
