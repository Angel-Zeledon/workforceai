/** First-visit note on a new pipeline: where you are and the one next thing, whichever way you got here. */
import { Compass } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';

export type CoachKind = 'new' | 'case';

export function StageCoach({
  kind,
  steps,
  models,
  onDismiss,
}: {
  kind: CoachKind;
  steps: number;
  models: number;
  onDismiss: () => void;
}) {
  const { t } = useTranslation('studio');
  return (
    <div
      role="status"
      data-testid="stage-coach"
      className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-[12px] border border-accent-200 bg-accent-50/60 px-3.5 py-2.5 text-[13px] text-ink-800 dark:border-accent-900 dark:bg-accent-950/30 dark:text-ink-100"
    >
      <span className="flex min-w-0 items-start gap-2">
        <Compass aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" />
        <span>
          <span className="font-semibold">{t(`coach.${kind}.title`)}</span>{' '}
          <span className="text-ink-700 dark:text-ink-200">{t(`coach.${kind}.body`, { steps, models })}</span>
        </span>
      </span>
      <Button onClick={onDismiss}>{t('coach.ok')}</Button>
    </div>
  );
}
