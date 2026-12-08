/**
 * The business questions as cards. Each card links to the guided flow
 * (`/workspaces/:wsId/start?q=<question>`); nothing is created by a click.
 */
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { QUESTIONS, startPath, type QuestionId } from './questions';

export function QuestionCards({
  wsId,
  onPick,
  compact = false,
}: {
  wsId: string;
  /** Picking stays on the page (the flow itself); without it the cards are links. */
  onPick?: (id: QuestionId) => void;
  /** Smaller cards (workspace home). */
  compact?: boolean;
}) {
  const { t } = useTranslation('workspaces');
  return (
    <ul
      aria-label={t('start.questionsAria')}
      className={`grid grid-cols-1 gap-3 sm:grid-cols-2 ${compact ? 'lg:grid-cols-4' : 'xl:grid-cols-4'}`}
    >
      {QUESTIONS.map((q) => {
        const inner = (
          <>
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-accent-500/15 dark:text-accent-400">
              <q.icon className="h-[18px] w-[18px]" aria-hidden />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-ink-900 group-hover:text-accent-700 dark:text-ink-50 dark:group-hover:text-accent-400">
                {t(`start.questions.${q.id}.title`)}
              </span>
              {compact ? null : (
                <span className="mt-1 block text-xs text-ink-500 dark:text-ink-400">
                  {t(`start.questions.${q.id}.hint`)}
                </span>
              )}
            </span>
            <ArrowRight className="mt-0.5 h-4 w-4 shrink-0 text-ink-400 group-hover:text-accent-600" aria-hidden />
          </>
        );
        const cls =
          'group flex h-full w-full items-start gap-3 rounded-xl border border-[#ececef] bg-white p-3.5 text-left transition-colors hover:border-accent-300 hover:bg-accent-50/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:border-ink-800 dark:bg-ink-900 dark:hover:border-accent-700 dark:hover:bg-ink-800/60';
        return (
          <li key={q.id}>
            {onPick ? (
              <button type="button" className={cls} onClick={() => onPick(q.id)}>
                {inner}
              </button>
            ) : (
              <Link to={startPath(wsId, q.id)} className={cls}>
                {inner}
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}
