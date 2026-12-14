import { Navigate, useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CloudOff } from 'lucide-react';
import { setupApi } from '@/api/endpoints';
import { FullPageLoader, FullPageMessage } from '@/components/FullPageState';

/** react-query key of `GET /setup/status` (Setup seeds it after bootstrapping). */
export const SETUP_STATUS_KEY = ['setup', 'status'] as const;

/** Readable whatever the server state: the legal pages, the status page and hosted agent chats. */
function isAlwaysPublic(pathname: string): boolean {
  return pathname.startsWith('/legal/') || pathname === '/status' || pathname.startsWith('/a/');
}

/**
 * First-run routing, above every other gate. Until the server is
 * bootstrapped every route goes to /setup; once it is, /setup goes to
 * /login (whose own gate forwards a signed-in user home). The status is
 * fetched once per page load: bootstrapping is one-way.
 */
export function BootstrapGate({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation();
  const { t } = useTranslation();
  const status = useQuery({
    queryKey: SETUP_STATUS_KEY,
    queryFn: setupApi.status,
    staleTime: Infinity,
    retry: 1,
  });

  if (isAlwaysPublic(pathname)) return <>{children}</>;
  if (!status.data) {
    if (status.isError) {
      return (
        <FullPageMessage
          role="alert"
          icon={<CloudOff size={20} aria-hidden />}
          title={t('app.unreachableTitle')}
          body={t('app.unreachableBody')}
        >
          <button
            type="button"
            className="btn-accent"
            disabled={status.isFetching}
            onClick={() => void status.refetch()}
          >
            {t('actions.retry')}
          </button>
        </FullPageMessage>
      );
    }
    return <FullPageLoader />;
  }
  const onSetup = pathname === '/setup';
  if (!status.data.is_bootstrapped && !onSetup) return <Navigate to="/setup" replace />;
  if (status.data.is_bootstrapped && onSetup) return <Navigate to="/login" replace />;
  return <>{children}</>;
}
