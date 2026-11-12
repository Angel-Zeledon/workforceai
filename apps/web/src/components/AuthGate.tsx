import { useEffect, useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';

/**
 * Guards authenticated routes. If there's an access token, render children.
 * If there's only a refresh token (e.g. after a reload), try to refresh
 * once before bouncing to /login. A network/5xx refresh failure keeps the
 * session and shows a retry prompt instead.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const loc = useLocation();
  const accessToken = useAuthStore((s) => s.accessToken);
  const refreshToken = useAuthStore((s) => s.refreshToken);
  const refresh = useAuthStore((s) => s.refresh);
  const lastRefreshError = useAuthStore((s) => s.lastRefreshError);
  const [resolving, setResolving] = useState(!accessToken && !!refreshToken);

  useEffect(() => {
    if (!accessToken && refreshToken) {
      refresh().finally(() => setResolving(false));
    }
  }, [accessToken, refreshToken, refresh]);

  if (resolving) {
    return (
      <div className="min-h-screen flex items-center justify-center text-ink-500">
        Restoring session…
      </div>
    );
  }
  // Tokens survive but the refresh failed for a network/5xx reason: the session
  // is not dead, so offer a retry instead of bouncing to /login.
  if (!useAuthStore.getState().accessToken && refreshToken && lastRefreshError) {
    return (
      <div
        role="alert"
        className="min-h-screen flex flex-col items-center justify-center gap-3 text-ink-500 dark:text-ink-400"
      >
        <p>Can&apos;t reach the server.</p>
        <button
          type="button"
          className="btn-primary"
          onClick={() => {
            setResolving(true);
            void refresh().finally(() => setResolving(false));
          }}
        >
          Retry
        </button>
        <button
          type="button"
          className="text-sm underline hover:text-ink-900 dark:hover:text-ink-50"
          onClick={() => useAuthStore.getState().clear()}
        >
          Sign out
        </button>
      </div>
    );
  }
  if (!useAuthStore.getState().accessToken) {
    return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  }
  return <>{children}</>;
}
