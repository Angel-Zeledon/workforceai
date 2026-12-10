/** Why a prediction came back without its reasons (the answer itself still stands). */
import { Info } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { ExplanationError } from '@/api/rai';

const KNOWN = new Set([
  'explain_not_for_public',
  'explain_not_for_challenger',
  'explain_rows_unusable',
  'explain_failed',
  'explain_daily_limit',
  'explain_not_available_for_task',
  'explain_too_costly',
  'explain_timeout',
]);

export function ExplanationErrorNote({ error }: { error: ExplanationError }) {
  const { t } = useTranslation('rai');
  const known = KNOWN.has(error.code);
  return (
    <p role="status" className="flex items-start gap-2 text-[12.5px] text-ink-700 dark:text-ink-200" data-testid="explanation-error">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
      <span>{known ? t(`explainError.${error.code}` as 'explainError.explain_failed') : error.detail || t('explainError.explain_failed')}</span>
    </p>
  );
}
