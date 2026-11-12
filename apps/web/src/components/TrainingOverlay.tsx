/**
 * Full-panel training loading screen shown after "Train N algorithms".
 * Purely aesthetic network animation (shared `NetworkAnimation`) behind a
 * glass card with real progress from `useRunProgress`; navigates to the
 * results page when the run succeeds.
 */

import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { NetworkAnimation } from '@/components/NetworkAnimation';
import { useRunProgress } from '@/hooks/useRunProgress';

function formatEta(ms: number): string {
  const s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return `${s} sec`;
  const m = Math.round(s / 60);
  return `${m} min`;
}

export interface TrainingOverlayProps {
  runId: string;
  /** Hide the overlay without cancelling the run. */
  onBackground: () => void;
  /** Failure path: return to the algorithm picker. */
  onBackToAlgorithms: () => void;
}

export function TrainingOverlay({
  runId,
  onBackground,
  onBackToAlgorithms,
}: TrainingOverlayProps) {
  const nav = useNavigate();
  const p = useRunProgress(runId);

  const navigated = useRef(false);
  useEffect(() => {
    if (p.status === 'succeeded' && !navigated.current) {
      navigated.current = true;
      nav(`/runs/${runId}/results`, { replace: true });
    }
  }, [p.status, runId, nav]);

  const failed = p.status === 'failed' || p.status === 'cancelled';

  // Screen-reader announcement, only when the algorithm index changes.
  const [announce, setAnnounce] = useState('');
  const lastK = useRef(0);
  useEffect(() => {
    if (p.algoTotal > 0 && p.runningModel && p.algoIndex !== lastK.current) {
      lastK.current = p.algoIndex;
      setAnnounce(`Training algorithm ${p.algoIndex} of ${p.algoTotal}: ${p.runningModel}`);
    }
  }, [p.algoIndex, p.algoTotal, p.runningModel]);

  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (failed) headingRef.current?.focus();
  }, [failed]);

  const lostContact = !!p.queryError && !failed;
  const pct = p.total > 0 ? Math.min(100, (p.finished / p.total) * 100) : 0;

  let line: string;
  if (p.baselineRunning) line = 'Preparing baseline';
  else if (p.algoTotal === 0) line = 'Preparing algorithms';
  else line = `Algorithm ${p.algoIndex} of ${p.algoTotal}`;

  return (
    <div
      data-testid="training-overlay"
      className="relative flex min-h-[400px] flex-1 items-center justify-center overflow-hidden rounded-[14px] border border-ink-200 bg-[radial-gradient(circle_at_50%_40%,#ffffff,#f4f6fb)] px-4 py-10 dark:border-ink-800 dark:bg-[radial-gradient(circle_at_50%_40%,#09090b,#0b1020)]"
    >
      <NetworkAnimation />
      <div className="relative w-full max-w-sm rounded-2xl border border-ink-200 bg-white/80 p-6 text-center backdrop-blur dark:border-ink-800 dark:bg-ink-900/80">
        <div aria-live="polite" role="status" className="sr-only">
          {announce}
        </div>
        <h2
          ref={headingRef}
          tabIndex={-1}
          className="text-base font-semibold text-ink-900 outline-none dark:text-ink-50"
        >
          {failed ? 'Training failed' : 'Training'}
        </h2>
        {failed ? (
          <div className="mt-3 space-y-3">
            <p className="error break-words text-left text-sm">
              {p.error ??
                (p.status === 'cancelled' ? 'The run was cancelled.' : 'The run did not finish.')}
            </p>
            {p.firstTrialError && (
              <p className="line-clamp-3 break-words text-left text-xs text-ink-500">
                {p.firstTrialError}
              </p>
            )}
            <Link to={`/runs/${runId}`} className="block text-xs text-accent-600 hover:underline">
              View run log
            </Link>
            <button type="button" className="btn-primary" onClick={onBackToAlgorithms}>
              Back to algorithms
            </button>
          </div>
        ) : (
          <>
            <p className="mt-2 text-sm text-ink-700 dark:text-ink-300">
              {p.baselineRunning || p.algoTotal === 0 ? (
                line
              ) : (
                <>
                  Algorithm{' '}
                  <strong>
                    {p.algoIndex} of {p.algoTotal}
                  </strong>
                  {p.runningModel ? ` · ${p.runningModel}` : ''}
                </>
              )}
            </p>
            <p className="mt-1 text-xs text-ink-500">
              {p.etaMs != null
                ? `About ${formatEta(p.etaMs)} left`
                : 'Estimating time left…'}
            </p>
            {lostContact && (
              <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
                Lost contact with the server {'—'} retrying{'…'}
                {p.queryFailures >= 3 && (
                  <button type="button" className="btn-ghost ml-2 text-xs" onClick={p.retry}>
                    Retry
                  </button>
                )}
              </p>
            )}
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(pct)}
              className="mt-4 h-1 overflow-hidden rounded-full bg-ink-200 dark:bg-ink-800"
            >
              <div
                className="h-full rounded-full transition-[width] duration-500"
                style={{
                  width: `${pct}%`,
                  background: 'linear-gradient(135deg, #2563eb, #06b6d4)',
                }}
              />
            </div>
            <button type="button" className="btn-ghost mt-4 text-xs" onClick={onBackground}>
              Run in background
            </button>
          </>
        )}
      </div>
    </div>
  );
}
