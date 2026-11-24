/** What to know before trusting a trained model: the notes the worker recorded. */
import { TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { trialNotes } from '@/api/errors';

export function TrialWarnings({
  notes: recorded,
  model,
}: {
  notes: { code: string; params: Record<string, unknown> }[] | undefined;
  model: string;
}) {
  const { t } = useTranslation('errors');
  const notes = trialNotes({ _notes: recorded });
  if (notes.length === 0) return null;
  return (
    <details className="mt-1 max-w-[46ch] whitespace-normal text-[12px] font-normal">
      <summary
        className="inline-flex cursor-pointer items-center gap-1 rounded text-warning-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-warning-300"
        aria-label={t('preflight.trialWarningsAria', { count: notes.length, model })}
      >
        <TriangleAlert size={12} aria-hidden />
        {t('preflight.trialWarnings', { count: notes.length })}
      </summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-ink-700 dark:text-ink-200">
        {notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </details>
  );
}
