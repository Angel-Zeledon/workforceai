/** Compact status chip for a training run hidden with "Run in background". */

import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useRunProgress } from '@/hooks/useRunProgress';
import { useRunLinks } from '@/nav/runLinks';

export function TrainingChip({
  runId,
  onDismiss,
}: {
  runId: string;
  onDismiss: () => void;
}) {
  const { t } = useTranslation('runs');
  const p = useRunProgress(runId);
  const links = useRunLinks();
  const done = p.status === 'succeeded';
  const failed = p.status === 'failed' || p.status === 'cancelled';
  const label = done
    ? t('trainingChip.finished')
    : failed
      ? t('trainingChip.failed')
      : p.algoTotal > 0
        ? t('trainingChip.progress', { index: p.algoIndex, total: p.algoTotal })
        : t('trainingChip.training');
  return (
    <div
      data-testid="training-chip"
      className="flex items-center gap-2 rounded-full border border-ink-200 bg-white px-3 py-1 text-xs dark:border-ink-800 dark:bg-ink-900"
    >
      <span className="text-ink-700 dark:text-ink-300">{label}</span>
      <Link
        to={done ? links.results(runId) : links.training(runId)}
        className="text-accent-600 hover:underline"
      >
        {t('actions.view', { ns: 'common' })}
      </Link>
      {(done || failed) && (
        <button type="button" className="btn-ghost px-1 text-xs" onClick={onDismiss}>
          {t('trainingChip.dismiss')}
        </button>
      )}
    </div>
  );
}
