/**
 * Status strip of a training run that is not the full-panel overlay: after
 * "Run in background", on any other step, and after a reload. Same words and
 * same controls everywhere: progress, View, Cancel; and a notice when done.
 */

import { useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { useRunProgress } from '@/hooks/useRunProgress';
import { useRunLinks } from '@/nav/runLinks';
import { useJobFinishedSound } from '@/hooks/useSoundCues';

export function TrainingChip({
  runId,
  onDismiss,
  onFinished,
}: {
  runId: string;
  onDismiss: () => void;
  /** Called once when this run ends well (a notice, not a page change). */
  onFinished?: () => void;
}) {
  const { t } = useTranslation('runs');
  const p = useRunProgress(runId);
  const links = useRunLinks();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const cancel = useMutation({
    mutationFn: () => runsApi.cancel(runId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  });
  const done = p.status === 'succeeded';
  const failed = p.status === 'failed' || p.status === 'cancelled';
  const live = !done && !failed;
  useJobFinishedSound(p.status);

  const told = useRef(false);
  useEffect(() => {
    if (done && !told.current) {
      told.current = true;
      void qc.invalidateQueries({ queryKey: ['runs'] });
      onFinished?.();
    }
  }, [done, onFinished, qc]);

  const label = done
    ? t('trainingChip.finished')
    : failed
      ? t('trainingChip.failed')
      : p.algoTotal > 0
        ? t('trainingChip.progress', { index: p.algoIndex, total: p.algoTotal })
        : t('trainingChip.training');
  const pct = p.total > 0 ? Math.min(100, (p.finished / p.total) * 100) : 0;
  return (
    <div
      data-testid="training-chip"
      role="status"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[12px] border border-ink-200 bg-white px-3.5 py-2 text-[13px] dark:border-ink-800 dark:bg-ink-900"
    >
      <span className="font-medium text-ink-800 dark:text-ink-100">{label}</span>
      {live && (
        <span
          aria-hidden
          className="h-1 w-24 overflow-hidden rounded-full bg-ink-200 dark:bg-ink-800"
        >
          <span
            className="block h-full rounded-full bg-accent-600 transition-[width] duration-500"
            style={{ width: `${pct}%` }}
          />
        </span>
      )}
      <Link
        to={done ? links.results(runId) : links.training(runId)}
        className="font-medium text-accent-700 hover:underline dark:text-accent-300"
      >
        {done ? t('trainingChip.viewResults') : t('actions.view', { ns: 'common' })}
      </Link>
      {live && (
        <button
          type="button"
          className="btn-ghost px-1 text-[13px] text-danger-700 dark:text-danger-400"
          disabled={cancel.isPending}
          onClick={() => setConfirm(true)}
        >
          {cancel.isPending ? t('runDetail.cancelling') : t('trainingOverlay.cancel')}
        </button>
      )}
      {(done || failed) && (
        <button type="button" className="btn-ghost px-1 text-[13px]" onClick={onDismiss}>
          {t('trainingChip.dismiss')}
        </button>
      )}
      {cancel.error && (
        <span role="alert" className="error w-full !text-xs">
          {errorMessage(cancel.error)}
        </span>
      )}
      {confirm && (
        <Dialog
          open
          size="sm"
          onClose={() => setConfirm(false)}
          title={t('runPage.cancelTitle')}
          footer={
            <>
              <Button onClick={() => setConfirm(false)}>{t('actions.cancel', { ns: 'common' })}</Button>
              <button
                type="button"
                className="btn-danger"
                onClick={() => {
                  setConfirm(false);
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
