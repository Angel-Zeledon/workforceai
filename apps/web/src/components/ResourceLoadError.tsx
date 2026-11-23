import type { ReactNode } from 'react';
import { TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { buttonClass } from '@/components/ui/buttonStyles';

/**
 * In-page "this workspace/project could not be opened" state (403, 404,
 * deleted, offline). It renders inside the app shell, so the sidebar stays
 * put and the user always has a way out (retry, back to the list).
 */
export function ResourceLoadError({
  title,
  error,
  backTo,
  backLabel,
  onRetry,
  children,
}: {
  title: string;
  error: unknown;
  backTo: string;
  backLabel: string;
  onRetry?: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation('common');
  return (
    <div
      role="alert"
      className="mx-auto mt-10 w-full max-w-md rounded-[14px] border border-[#ececef] bg-white p-6 text-center shadow-soft-1 dark:border-ink-800 dark:bg-ink-900 sm:p-8"
    >
      <div className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-[12px] bg-danger-50 text-danger-600 dark:bg-danger-500/15 dark:text-danger-500">
        <TriangleAlert className="h-5 w-5" aria-hidden />
      </div>
      <h1 className="text-lg font-semibold tracking-tight text-ink-900 dark:text-ink-50">{title}</h1>
      <p className="mt-2 text-sm text-ink-500 dark:text-ink-400">{errorMessage(error)}</p>
      {children}
      <div className="mt-6 flex flex-col-reverse items-stretch justify-center gap-2 sm:flex-row sm:items-center">
        <Link to={backTo} className={buttonClass('secondary')}>
          {backLabel}
        </Link>
        {onRetry ? (
          <Button variant="primary" onClick={onRetry}>
            {t('actions.retry')}
          </Button>
        ) : null}
      </div>
    </div>
  );
}
