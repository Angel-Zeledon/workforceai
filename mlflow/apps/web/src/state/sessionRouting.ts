/**
 * Session-aware routing helpers shared by the route gates and the auth pages.
 */
import { useAuthStore } from '@/state/auth';

/** Pages only for signed-out users; a signed-in visitor is sent on. */
export const GUEST_PATHS = ['/login', '/signup', '/setup', '/forgot-password'] as const;

/**
 * Where the session stands, derived from the store (never local state, so
 * every gate agrees and reacts to refreshes, logouts and other tabs):
 * - `authed`: an access token is in memory;
 * - `resolving`: only a refresh token (reload, or sign-in in another tab);
 * - `unreachable`: the last refresh failed for a network/5xx reason;
 * - `anon`: no session.
 */
export type SessionStatus = 'authed' | 'resolving' | 'unreachable' | 'anon';

export function useSessionStatus(): SessionStatus {
  const accessToken = useAuthStore((s) => s.accessToken);
  const refreshToken = useAuthStore((s) => s.refreshToken);
  const lastRefreshError = useAuthStore((s) => s.lastRefreshError);
  if (accessToken) return 'authed';
  if (refreshToken) return lastRefreshError ? 'unreachable' : 'resolving';
  return 'anon';
}

/**
 * The in-app path a guest page should return to: `state.from` set by
 * `<AuthGate>`, if it is a same-origin path that is not itself a guest page.
 */
export function returnPath(state: unknown): string | null {
  const from = (state as { from?: unknown } | null)?.from;
  let path: string | null = null;
  if (typeof from === 'string') path = from;
  else if (from && typeof from === 'object') {
    const f = from as { pathname?: unknown; search?: unknown; hash?: unknown };
    if (typeof f.pathname === 'string') {
      path = `${f.pathname}${typeof f.search === 'string' ? f.search : ''}${typeof f.hash === 'string' ? f.hash : ''}`;
    }
  }
  if (!path || !path.startsWith('/') || path.startsWith('//') || path.includes('\\')) return null;
  const pathname = path.split(/[?#]/, 1)[0];
  if ((GUEST_PATHS as readonly string[]).includes(pathname)) return null;
  return path;
}
