/** Progress, cancel and the coded error of a background report computation. */
import { Loader2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { localizeCode } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { JOB_PHASES, type JobPhase, type ReportJob } from './valreportTypes';

const phaseOf = (p: string): JobPhase => ((JOB_PHASES as readonly string[]).includes(p) ? (p as JobPhase) : 'loading');

export function JobProgress({
  job,
  canCancel,
  cancelling,
  onCancel,
}: {
  job: ReportJob | null;
  canCancel: boolean;
  cancelling: boolean;
  onCancel: () => void;
}) {
  const { t } = useTranslation('valreport');
  if (!job) return null;
  if (job.status === 'queued' || job.status === 'running') {
    const { done, total } = job.progress;
    const pct = total > 0 ? Math.round((Math.min(done, total) / total) * 100) : 0;
    return (
      <div role="status" aria-live="polite" className="mt-3 space-y-1.5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-600 dark:text-ink-300">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
          <span>{t(`job.phase.${phaseOf(job.progress.phase)}`)}</span>
          {total > 0 && (
            <span className="tabular-nums text-ink-500 dark:text-ink-400">
              {t('job.step', { done: Math.min(done + 1, total), total })}
            </span>
          )}
          {canCancel && (
            <Button variant="ghost" className="ml-auto" disabled={cancelling} onClick={onCancel}>
              <X className="h-3.5 w-3.5" aria-hidden />
              {cancelling ? t('job.cancelling') : t('job.cancel')}
            </Button>
          )}
        </div>
        <div
          className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          aria-label={t('job.progress')}
        >
          <div className="h-full rounded-full bg-accent-600 transition-all" style={{ width: `${pct}%` }} />
        </div>
      </div>
    );
  }
  if (job.status === 'failed') {
    const why = job.error ? localizeCode(job.error.code, job.error.params, job.error.message) : null;
    return (
      <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
        {t('job.failed')} {why}
      </p>
    );
  }
  if (job.status === 'cancelled') {
    return (
      <p role="status" className="mt-2 text-xs text-ink-500 dark:text-ink-400">
        {t('job.cancelled')}
      </p>
    );
  }
  return null;
}
