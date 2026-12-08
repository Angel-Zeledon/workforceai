/**
 * "Start with a question" on the workspace home: the question cards while the
 * workspace is empty, and "Continue where you left off" while a started
 * question is not finished. Reads local progress only (no request).
 */
import { Link } from 'react-router-dom';
import { ArrowRight, Lightbulb } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { buttonClass } from '@/components/ui/buttonStyles';
import { useAuthStore } from '@/state/auth';
import { QuestionCards } from './QuestionCards';
import { questionById, startPath } from './questions';
import { readStartProgress } from './startProgress';

export function StartHome({ wsId, empty }: { wsId: string; empty: boolean }) {
  const { t } = useTranslation('workspaces');
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const progress = readStartProgress(userId, wsId);
  const open = progress && !progress.done ? questionById(progress.question) : null;

  if (!open && !empty) return null;

  return (
    <div className="space-y-4">
      {open ? (
        <section
          aria-labelledby="start-continue"
          className="flex flex-wrap items-center gap-3 rounded-xl border border-accent-200 bg-accent-50/60 p-3.5 dark:border-accent-500/30 dark:bg-accent-500/10"
        >
          <open.icon className="h-5 w-5 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
          <div className="min-w-0 flex-1">
            <h2 id="start-continue" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
              {t('start.home.continueTitle')}
            </h2>
            <p className="text-[13px] text-ink-700 dark:text-ink-200">{t(`start.questions.${open.id}.title`)}</p>
          </div>
          <Link to={startPath(wsId, open.id)} className={buttonClass('primary')}>
            {t('start.home.continue')}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </section>
      ) : null}
      {empty ? (
        <section aria-labelledby="start-home" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 id="start-home" className="flex items-center gap-2 text-base font-semibold text-ink-900 dark:text-ink-50">
                <Lightbulb className="h-[18px] w-[18px] text-accent-600" aria-hidden />
                {t('start.home.title')}
              </h2>
              <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{t('start.home.body')}</p>
            </div>
            <Link
              to={startPath(wsId)}
              className="text-[13px] font-medium text-accent-700 hover:underline dark:text-accent-400"
            >
              {t('start.home.all')}
            </Link>
          </div>
          <QuestionCards wsId={wsId} compact />
        </section>
      ) : null}
    </div>
  );
}
