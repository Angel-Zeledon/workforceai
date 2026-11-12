/** Compact status chip for a training run hidden with "Run in background". */

import { Link } from 'react-router-dom';
import { useRunProgress } from '@/hooks/useRunProgress';

export function TrainingChip({
  runId,
  onDismiss,
}: {
  runId: string;
  onDismiss: () => void;
}) {
  const p = useRunProgress(runId);
  const done = p.status === 'succeeded';
  const failed = p.status === 'failed' || p.status === 'cancelled';
  const label = done
    ? 'Training finished'
    : failed
      ? 'Training failed'
      : p.algoTotal > 0
        ? `Training · ${p.algoIndex} of ${p.algoTotal}`
        : 'Training';
  return (
    <div
      data-testid="training-chip"
      className="flex items-center gap-2 rounded-full border border-ink-200 bg-white px-3 py-1 text-xs dark:border-ink-800 dark:bg-ink-900"
    >
      <span className="text-ink-700 dark:text-ink-300">{label}</span>
      <Link
        to={done ? `/runs/${runId}/results` : `/runs/${runId}`}
        className="text-accent-600 hover:underline"
      >
        View
      </Link>
      {(done || failed) && (
        <button type="button" className="btn-ghost px-1 text-xs" onClick={onDismiss}>
          Dismiss
        </button>
      )}
    </div>
  );
}
