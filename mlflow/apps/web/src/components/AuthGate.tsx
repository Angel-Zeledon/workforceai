import { useEffect } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { CloudOff } from 'lucide-react';
import { useAuthStore } from '@/state/auth';
import { returnPath, useSessionStatus, type SessionStatus } from '@/state/sessionRouting';
import { FullPageLoader, FullPageMessage } from '@/components/FullPageState';

/** While `resolving`, restore the session once (the store's refresh is single-flight). */
function useResolveSession(status: SessionStatus): void {
  const refresh = useAuthStore((s) => s.refresh);
  const refreshToken = useAuthStore((s) => s.refreshToken);
  useEffect(() => {
    if (status === 'resolving') void refresh();
  }, [status, refreshToken, refresh]);
}

/** Shown when the session survives but the server cannot be reached. */
function Unreachable() {
  const { t } = useTranslation('auth');
  const refresh = useAuthStore((s) => s.refresh);
  return (
    <FullPageMessage
      role="alert"
      icon={<CloudOff size={20} aria-hidden />}
      title={t('gate.unreachable')}
      body={t('app.unreachableBody', { ns: 'common' })}
    >
      <button
        type="button"
        className="btn-secondary"
        onClick={() => useAuthStore.getState().clear('signedOut')}
      >
        {t('gate.signOut')}
      </button>
      <button type="button" className="btn-accent" onClick={() => void refresh()}>
        {t('actions.retry', { ns: 'common' })}
      </button>
    </FullPageMessage>
  );
}

/**
 * Guards authenticated routes. Children (the app shell and its queries)
 * render only once an access token exists. A reload restores the session from
 * the refresh token behind a full-page loader. A network/5xx failure keeps the
 * session and offers a retry. Without a session the user goes to /login,
 * carrying the full original URL (path, query, hash) to come back to; after
 * an explicit sign-out the return path is dropped.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const loc = useLocation();
  const { t } = useTranslation('auth');
  const status = useSessionStatus();
  const sessionEnd = useAuthStore((s) => s.sessionEnd);
  useResolveSession(status);

  if (status === 'resolving') return <FullPageLoader label={t('gate.restoring')} />;
  if (status === 'unreachable') return <Unreachable />;
  if (status === 'anon') {
    const state =
      sessionEnd === 'signedOut' ? undefined : { from: `${loc.pathname}${loc.search}${loc.hash}` };
    return <Navigate to="/login" replace state={state} />;
  }
  return <>{children}</>;
}

/**
 * Wraps /login, /signup, /setup and /forgot-password: a signed-in user goes
 * to the page they came for (`state.from`) or the app home. A stored refresh
 * token is tried first, so a reload on /login of a live session skips the
 * form. If the server is unreachable the form shows anyway.
 */
export function GuestOnly({ children }: { children: React.ReactNode }) {
  const loc = useLocation();
  const { t } = useTranslation('auth');
  const status = useSessionStatus();
  useResolveSession(status);

  if (status === 'resolving') return <FullPageLoader label={t('gate.restoring')} />;
  if (status === 'authed') return <Navigate to={returnPath(loc.state) ?? '/'} replace />;
  return <>{children}</>;
}
