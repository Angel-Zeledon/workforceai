import { useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import { WifiOff } from 'lucide-react';

function subscribe(onChange: () => void): () => void {
  window.addEventListener('online', onChange);
  window.addEventListener('offline', onChange);
  return () => {
    window.removeEventListener('online', onChange);
    window.removeEventListener('offline', onChange);
  };
}

const isOnline = (): boolean => (typeof navigator === 'undefined' ? true : navigator.onLine !== false);

/**
 * Says so when the browser loses its connection, instead of leaving every
 * button to fail one by one. Disappears by itself when the connection returns
 * (TanStack Query refetches on reconnect).
 */
export function OfflineBanner() {
  const { t } = useTranslation();
  const online = useSyncExternalStore(subscribe, isOnline, () => true);
  if (online) return null;
  return (
    <div
      role="status"
      className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <WifiOff size={16} className="shrink-0" aria-hidden />
      <span>{t('app.offline.banner')}</span>
    </div>
  );
}
