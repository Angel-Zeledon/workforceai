import { AlertCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';

/**
 * Inline "this failed to load" card: the localised error plus a Retry button.
 * Use it where a list/detail query has no data and `isError` is true, so the
 * page never renders blank.
 */
export function RetryErrorCard({
  error,
  onRetry,
  title,
}: {
  error: unknown;
  onRetry: () => void;
  /** Heading; defaults to the generic "Something went wrong." */
  title?: string;
}) {
  const { t } = useTranslation('common');
  return (
    <div
      role="alert"
      className="card flex flex-col gap-3 border-danger-200 dark:border-danger-500/40 sm:flex-row sm:items-center"
    >
      <AlertCircle className="h-5 w-5 shrink-0 text-danger-600 dark:text-danger-400" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold">{title ?? t('states.error')}</p>
        <p className="mt-0.5 break-words text-sm text-ink-600 dark:text-ink-400">{errorMessage(error)}</p>
      </div>
      <Button onClick={onRetry}>{t('actions.retry')}</Button>
    </div>
  );
}
