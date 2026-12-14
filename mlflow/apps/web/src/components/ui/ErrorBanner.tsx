import { AlertCircle } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { localizeError } from '@/api/errors';
import { Button } from '@/components/ui/Button';

/** Statuses whose generic sentence does not already say what to do next. */
const FIX_STATUSES = new Set([400, 403, 404, 413, 422, 500, 502, 503]);

export interface ErrorBannerProps {
  /** The thrown value (axios error, Error, string). Coded API errors are localised. */
  error: unknown;
  /** Heading above the message (what was being attempted). Cards only. */
  title?: string;
  /** Adds a Retry button. */
  onRetry?: () => void;
  /**
   * `inline` is one red line under a field or button (default);
   * `card` is a bordered block for a failed load or a failed page-level action.
   */
  variant?: 'inline' | 'card';
  className?: string;
}

/**
 * The app's one way to show a failed request: the localised sentence, then a
 * line saying how to fix it when the sentence alone does not (permission,
 * not found, validation, server). Coded errors already carry their own
 * remedy, so no extra line is added for them.
 */
export function ErrorBanner({ error, title, onRetry, variant = 'inline', className = '' }: ErrorBannerProps) {
  const { t } = useTranslation('errors');
  const l = localizeError(error);
  const message = l.details && l.details !== l.message ? `${l.message} (${l.details})` : l.message;
  let fix: string | null = null;
  if (l.known) fix = null;
  else if (l.status === undefined && message === t('network')) fix = null;
  else if (l.status !== undefined && FIX_STATUSES.has(l.status)) fix = (t as unknown as (k: string, o?: Record<string, unknown>) => string)(`fix.${l.status}`);

  if (variant === 'inline') {
    return (
      <div role="alert" className={`text-sm text-danger-700 dark:text-danger-400 ${className}`}>
        <p className="break-words">{message}</p>
        {fix ? <p className="mt-0.5 break-words text-xs text-ink-600 dark:text-ink-400">{fix}</p> : null}
        {onRetry ? (
          <Button className="mt-2" onClick={onRetry}>
            {t('retry')}
          </Button>
        ) : null}
      </div>
    );
  }
  return (
    <div
      role="alert"
      className={`card flex flex-col gap-3 border-danger-200 dark:border-danger-500/40 sm:flex-row sm:items-center ${className}`}
    >
      <AlertCircle className="h-5 w-5 shrink-0 text-danger-600 dark:text-danger-400" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold">{title ?? t('title')}</p>
        <p className="mt-0.5 break-words text-sm text-ink-600 dark:text-ink-400">{message}</p>
        {fix ? <p className="mt-1 break-words text-xs text-ink-500 dark:text-ink-400">{fix}</p> : null}
      </div>
      {onRetry ? <Button onClick={onRetry}>{t('retry')}</Button> : null}
    </div>
  );
}
