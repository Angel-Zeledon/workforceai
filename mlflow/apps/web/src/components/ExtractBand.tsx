/** Confidence level of one row: a badge, plus the reasons in plain words. */
import { useTranslation } from 'react-i18next';
import type { ConfidenceBand } from '@/api/extractTypes';

const STYLE: Record<ConfidenceBand, string> = {
  high: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300',
  medium: 'bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-300',
  low: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
  none: 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300',
};

/** Turns a reason code such as `not_in_text:who` into a sentence. */
// eslint-disable-next-line react-refresh/only-export-components
export function useReasonText(): (reason: string) => string {
  const { t } = useTranslation('data');
  return (reason) => {
    const [code, field] = reason.split(':');
    return t(`extract.reason.${code}`, { defaultValue: reason, field: field ?? '' });
  };
}

export function BandBadge({ band }: { band: ConfidenceBand }) {
  const { t } = useTranslation('data');
  const note = band === 'none' ? undefined : t(`extract.bandNote.${band}`);
  return (
    <span
      title={note}
      className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-medium ${STYLE[band]}`}
    >
      {t(`extract.band.${band}`)}
    </span>
  );
}

export function Reasons({ reasons }: { reasons: string[] }) {
  const reasonText = useReasonText();
  if (reasons.length === 0) return null;
  return <span className="text-ink-500">{reasons.map((r) => reasonText(r)).join('; ')}</span>;
}
