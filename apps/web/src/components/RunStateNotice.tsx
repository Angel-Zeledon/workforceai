/**
 * Results of a run that has none yet (or never will): says what happened to it
 * and links its training and the results the person was looking at before.
 */
import { AlertTriangle, History, Info, Loader2, Settings2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { Run } from '@/api/types';
import { FailureNote } from '@/components/FailureNote';
import { buttonClass } from '@/components/ui/buttonStyles';
import { previousResultsUrl, useFlowMemory } from '@/nav/flowMemory';
import { useAuthStore } from '@/state/auth';

export function RunStateNotice({ run }: { run: Run }) {
  const { t } = useTranslation('runs');
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const memory = useFlowMemory(userId, run.project_id ?? '');
  if (run.status === 'succeeded') return null;
  const previous = previousResultsUrl(memory, run.id);
  const failed = run.status === 'failed';
  const pending = run.status === 'queued' || run.status === 'running';
  const Icon = failed ? AlertTriangle : pending ? Loader2 : Info;
  return (
    <div
      role="status"
      data-testid="run-state-notice"
      className={`flex flex-wrap items-start justify-between gap-3 rounded-[12px] border px-4 py-3 text-[13px] ${
        failed
          ? 'border-danger-200 bg-danger-50/60 text-ink-800 dark:border-danger-900 dark:bg-danger-950/20 dark:text-ink-100'
          : 'border-[#ececef] bg-white text-ink-700 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-200'
      }`}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        <Icon
          aria-hidden
          className={`mt-0.5 h-4 w-4 shrink-0 ${failed ? 'text-danger-600' : 'text-accent-600'} ${
            pending ? 'animate-spin motion-reduce:animate-none' : ''
          }`}
        />
        <div className="min-w-0">
          <p className="font-semibold text-ink-900 dark:text-ink-50">{t(`runState.${run.status}.title`)}</p>
          <p className="mt-0.5 text-[12.5px]">{t(`runState.${run.status}.body`)}</p>
          {failed && run.error && (
            <FailureNote
              className="mt-1.5 text-[12.5px]"
              error={run.error}
              code={run.error_code}
              params={run.error_params}
            />
          )}
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link to={`/runs/${run.id}?tab=log`} className={buttonClass('secondary')}>
          <Settings2 aria-hidden className="h-4 w-4 shrink-0" />
          {pending ? t('runState.seeTraining') : t('runState.seeHowTrained')}
        </Link>
        {previous && (
          <Link to={previous} className={buttonClass('secondary')}>
            <History aria-hidden className="h-4 w-4 shrink-0" />
            {t('runState.previousResults')}
          </Link>
        )}
      </div>
    </div>
  );
}
