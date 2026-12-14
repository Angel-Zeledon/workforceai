/** The one pill every run status renders through (same colours + casing everywhere). */
import { useTranslation } from 'react-i18next';

const TONE: Record<string, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-neutral',
};

export function RunStatusPill({ status }: { status: string }) {
  const { t } = useTranslation('runs');
  return (
    <span className={`${TONE[status] ?? 'pill-neutral'} first-letter:uppercase`}>
      {t(`runStatus.${status}`, { defaultValue: status })}
    </span>
  );
}
