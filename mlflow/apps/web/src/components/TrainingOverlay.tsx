/**
 * Full-panel training loading screen shown after "Train N algorithms".
 * Purely aesthetic network animation (shared `NetworkAnimation`) behind a
 * glass card with real progress from `useRunProgress`; navigates to the
 * results page when the run succeeds.
 */

import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { FailureNote } from '@/components/FailureNote';
import { NetworkAnimation } from '@/components/NetworkAnimation';
import { useRunProgress } from '@/hooks/useRunProgress';
import { useRunLinks } from '@/nav/runLinks';
import { formatInteger } from '@/i18n/format';

/** Time left as a catalogue key plus its (rounded) amount. */
function etaParts(ms: number) {
  const s = Math.max(1, Math.round(ms / 1000));
  if (s < 60) return { key: 'trainingOverlay.etaSeconds', n: s } as const;
  return { key: 'trainingOverlay.etaMinutes', n: Math.round(s / 60) } as const;
}

export interface TrainingOverlayProps {
  runId: string;
  /** Hide the overlay without cancelling the run. */
  onBackground: () => void;
  /** Training ended well (the results open right after). */
  onSucceeded?: () => void;
  /** Failure path: return to the algorithm picker. */
  onBackToAlgorithms: () => void;
}

export function TrainingOverlay({
  runId,
  onBackground,
  onSucceeded,
  onBackToAlgorithms,
}: TrainingOverlayProps) {
  const { t } = useTranslation('runs');
  const links = useRunLinks();
  const nav = useNavigate();
  const p = useRunProgress(runId);
  const qc = useQueryClient();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const cancel = useMutation({
    mutationFn: () => runsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs', runId] }),
  });

  const navigated = useRef(false);
  useEffect(() => {
    if (p.status === 'succeeded' && !navigated.current) {
      navigated.current = true;
      onSucceeded?.();
      nav(links.results(runId), { replace: true });
    }
  }, [p.status, runId, nav, links, onSucceeded]);

  const failed = p.status === 'failed' || p.status === 'cancelled';

  // Screen-reader announcement, only when the algorithm index changes.
  const [announce, setAnnounce] = useState('');
  const lastK = useRef(0);
  useEffect(() => {
    if (p.algoTotal > 0 && p.runningModel && p.algoIndex !== lastK.current) {
      lastK.current = p.algoIndex;
      setAnnounce(
        t('trainingOverlay.announce', {
          index: p.algoIndex,
          total: p.algoTotal,
          model: p.runningModel,
        }),
      );
    }
  }, [p.algoIndex, p.algoTotal, p.runningModel, t]);

  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (failed) headingRef.current?.focus();
  }, [failed]);

  const lostContact = !!p.queryError && !failed;
  const pct = p.total > 0 ? Math.min(100, (p.finished / p.total) * 100) : 0;

  let line: string;
  if (p.baselineRunning) line = t('trainingOverlay.preparingBaseline');
  else if (p.algoTotal === 0) line = t('trainingOverlay.preparingAlgorithms');
  else line = t('trainingOverlay.algorithm', { index: p.algoIndex, total: p.algoTotal });
  const eta = p.etaMs != null ? etaParts(p.etaMs) : null;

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
          {failed ? t('trainingOverlay.failedTitle') : t('trainingOverlay.title')}
        </h2>
        {failed ? (
          <div className="mt-3 space-y-3">
            <FailureNote
              className="error text-left text-sm"
              error={p.error}
              code={p.errorCode}
              params={p.errorParams}
              fallback={
                p.status === 'cancelled'
                  ? t('trainingOverlay.cancelled')
                  : t('trainingOverlay.unfinished')
              }
            />
            {p.firstTrialError && p.firstTrialError !== p.error && (
              <FailureNote
                className="text-left text-xs text-ink-500 dark:text-ink-400"
                error={p.firstTrialError}
                code={p.firstTrialErrorCode}
                params={p.firstTrialErrorParams}
              />
            )}
            <Link to={links.training(runId)} className="block text-xs text-accent-600 hover:underline">
              {t('trainingOverlay.viewLog')}
            </Link>
            <button type="button" className="btn-primary" onClick={onBackToAlgorithms}>
              {t('trainingOverlay.backToAlgorithms')}
            </button>
          </div>
        ) : (
          <>
            <p className="mt-2 text-sm text-ink-700 dark:text-ink-300">
              {p.baselineRunning || p.algoTotal === 0 ? (
                line
              ) : (
                <>
                  <Trans
                    t={t}
                    i18nKey="trainingOverlay.algorithmRich"
                    values={{ index: p.algoIndex, total: p.algoTotal }}
                    components={{ b: <strong /> }}
                  />
                  {p.runningModel ? ` · ${p.runningModel}` : ''}
                </>
              )}
            </p>
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {eta
                ? t(eta.key, { n: formatInteger(eta.n) })
                : t('trainingOverlay.estimating')}
            </p>
            {lostContact && (
              <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
                {t('trainingOverlay.lostContact')}
                {p.queryFailures >= 3 && (
                  <button type="button" className="btn-ghost ml-2 text-xs" onClick={p.retry}>
                    {t('actions.retry', { ns: 'common' })}
                  </button>
                )}
              </p>
            )}
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={t('trainingOverlay.progressAria')}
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
            {cancel.error && (
              <p role="alert" className="error mt-3 break-words text-left text-xs">
                {errorMessage(cancel.error)}
              </p>
            )}
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              <button type="button" className="btn-ghost text-xs" onClick={onBackground}>
                {t('trainingOverlay.background')}
              </button>
              <button
                type="button"
                className="btn-ghost text-xs text-danger-700 dark:text-danger-400"
                disabled={cancel.isPending}
                onClick={() => setConfirmCancel(true)}
              >
                {cancel.isPending ? t('runDetail.cancelling') : t('trainingOverlay.cancel')}
              </button>
            </div>
          </>
        )}
      </div>
      {confirmCancel && (
        <Dialog
          open
          size="sm"
          onClose={() => setConfirmCancel(false)}
          title={t('runPage.cancelTitle')}
          footer={
            <>
              <Button onClick={() => setConfirmCancel(false)}>
                {t('actions.cancel', { ns: 'common' })}
              </Button>
              <button
                type="button"
                className="btn-danger"
                onClick={() => {
                  setConfirmCancel(false);
                  cancel.mutate();
                }}
              >
                {t('runPage.cancelRun')}
              </button>
            </>
          }
        >
          {t('runPage.cancelBody')}
        </Dialog>
      )}
    </div>
  );
}
