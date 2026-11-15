/**
 * Live execution status for the Run a Pipeline Studio spec launched,
 * rendered inside the canvas's model-selection block.
 *
 * Closes the gap recorded in `STATUS.md` (2026-07-18): Execute used to
 * navigate straight to `/runs/:runId` because the canvas had no way to
 * show progress. It now stays put and this strip reports the run + every
 * trial live, with the full run page still one click away.
 *
 * Two pollers, both terminal-aware, both plain TanStack Query
 * `refetchInterval` predicates — the same mechanism `RunDetail.tsx` and
 * `WorkerLoadCard.tsx` already use, so there is no bespoke `setInterval`
 * to leak and unmount cleanup is React Query's problem, not ours:
 *
 *   - the Run row (2s, exactly `RunDetail`'s cadence) for the header
 *     pill and the run-level error;
 *   - the per-Trial list, delegated wholesale to the existing
 *     `<WorkerLoadCard>` (1.5s) which already renders the status grid,
 *     completion bar, ETA and per-trial failure detail.
 *
 * A Run that fails before scheduling a single Trial has no trial list to
 * report, which is why the run-level error is surfaced here rather than
 * left to `<WorkerLoadCard>`.
 */

import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { WorkerLoadCard } from '@/components/WorkerLoadCard';
import type { Run, RunStatus } from '@/api/types';

// Same vocabulary as RunDetail's header pill — an executing pipeline
// must not read differently here than it does on the run page.
const STATUS_PILL: Record<RunStatus, string> = {
  queued: 'pill-neutral',
  running: 'pill-accent',
  succeeded: 'pill-success',
  failed: 'pill-danger',
  cancelled: 'pill-warn',
};

function isPending(r: Run | undefined): boolean {
  return !!r && (r.status === 'queued' || r.status === 'running');
}

export interface PipelineStudioRunStatusProps {
  runId: string;
}

export function PipelineStudioRunStatus({ runId }: PipelineStudioRunStatusProps) {
  const { t } = useTranslation('studio');
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
    // Stop the moment the run is terminal. `false` tears the interval
    // down; unmounting the component does the same via the observer.
    refetchInterval: (q) => (isPending(q.state.data) ? 2000 : false),
  });

  const r = run.data;
  const pending = isPending(r);
  const terminal = !!r && !pending;

  return (
    <div className="space-y-2" data-testid="pipeline-run-status">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-[10px] uppercase tracking-wider text-ink-500 dark:text-ink-400">
            {t('runStatus.execution')}
          </span>
          {pending && (
            <span
              aria-hidden
              className="h-1.5 w-1.5 rounded-full bg-accent-500 animate-pulse"
            />
          )}
          <span
            className={`${r ? STATUS_PILL[r.status] : 'pill-neutral'} capitalize text-[10px]`}
          >
            {r ? t(`runStatus.status.${r.status}`) : t('runStatus.status.loading')}
          </span>
          <span className="font-mono text-[11px] text-ink-500 dark:text-ink-400 truncate">
            {runId.slice(0, 8)}
          </span>
        </div>
        <Link to={`/runs/${runId}`} className="btn-ghost text-xs shrink-0">
          {t('runStatus.openFullRun')}
        </Link>
      </div>

      {run.error && <p className="error">{errorMessage(run.error)}</p>}

      {r?.error && (
        <pre className="text-[11px] whitespace-pre-wrap break-words rounded-md border border-danger-200 dark:border-danger-500/30 bg-danger-50/60 dark:bg-danger-500/5 px-3 py-2 text-danger-700 dark:text-danger-400">
          {r.error}
        </pre>
      )}

      <WorkerLoadCard runId={runId} runIsTerminal={terminal} />
    </div>
  );
}
