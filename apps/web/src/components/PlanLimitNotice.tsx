/**
 * Error slot that turns an evaluation `plan_limit` refusal into a limit notice:
 * the server's sentence, a link to Usage & limits and "Buy a license"
 * (mailto sales). Any other error renders as plain text.
 */

import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowRight, Gauge } from 'lucide-react';
import { SALES_MAILTO } from '@/config';
import { errorMessage } from '@/api/client';
import { planLimitFromError, usagePlanPath } from '@/api/planLimit';

export interface PlanLimitNoticeProps {
  error: unknown;
  workspaceId: string | null | undefined;
  /** Message for errors that are not plan limits (defaults to `errorMessage`). */
  fallback?: string;
  className?: string;
}

export function PlanLimitNotice({ error, workspaceId, fallback, className = '' }: PlanLimitNoticeProps) {
  const { t } = useTranslation('settings');
  const limit = planLimitFromError(error);
  if (!limit) {
    return (
      <p role="alert" className={`error ${className}`}>
        {fallback ?? errorMessage(error)}
      </p>
    );
  }
  return (
    <div
      role="alert"
      className={`flex flex-col gap-2 rounded-[12px] border border-amber-200 bg-amber-50 px-3.5 py-3 text-sm text-amber-900 sm:flex-row sm:items-center sm:justify-between dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-100 ${className}`}
    >
      <div className="flex items-start gap-2.5">
        <Gauge className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <span>{limit.message}</span>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1">
        {workspaceId ? (
          <Link
            to={usagePlanPath(workspaceId)}
            className="inline-flex items-center gap-1 font-medium text-accent-700 hover:underline dark:text-accent-300"
          >
            {t('planLimitNotice.viewUsage')}
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        ) : null}
        <a
          href={SALES_MAILTO}
          className="inline-flex items-center gap-1 font-medium text-accent-700 hover:underline dark:text-accent-300"
        >
          {t('planLimitNotice.buyLicense')}
        </a>
      </div>
    </div>
  );
}
