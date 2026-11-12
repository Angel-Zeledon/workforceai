/**
 * Shared run/trial progress polling for the training loading screen.
 *
 * Two plain TanStack Query pollers (run row 2s, trial list 1.5s), both
 * terminal-aware. Nothing is fabricated: counts, the running model and the
 * ETA are all derived from API rows; the ETA is `null` until the first
 * non-baseline trial has finished.
 */

import { useQuery } from '@tanstack/react-query';
import { runsApi } from '@/api/endpoints';
import type { RunStatus } from '@/api/types';

export interface ProgressTrial {
  model_id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  duration_ms: number | null;
  is_baseline?: boolean;
  error?: string | null;
}

export interface RunProgress {
  /** All trials, baseline included (drives the progress bar). */
  total: number;
  /** Trials in a terminal state, baseline included. */
  finished: number;
  failed: number;
  /** Model id of the user algorithm currently running, if any. */
  runningModel: string | null;
  /** True when only the baseline trial is running. */
  baselineRunning: boolean;
  /** User algorithms only (baseline excluded) for the "k of N" label. */
  algoTotal: number;
  /** 1-based index of the algorithm being worked on, capped at algoTotal. */
  algoIndex: number;
  etaMs: number | null;
  status: RunStatus | null;
  /** Error of the first failed trial, if any. */
  firstTrialError: string | null;
}

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);

export function computeProgress(
  trials: ProgressTrial[],
  status: RunStatus | null,
): RunProgress {
  const user = trials.filter((t) => !t.is_baseline);
  const finished = trials.filter((t) => TERMINAL.has(t.status)).length;
  const failed = trials.filter((t) => t.status === 'failed').length;
  const running = trials.filter((t) => t.status === 'running');
  const remaining = trials.filter(
    (t) => t.status === 'queued' || t.status === 'running',
  ).length;
  const runningUser = running.find((t) => !t.is_baseline);
  const runningUserCount = running.filter((t) => !t.is_baseline).length;
  const userFinished = user.filter((t) => TERMINAL.has(t.status)).length;

  const durations = user
    .filter((t) => t.status === 'succeeded' && t.duration_ms != null)
    .map((t) => t.duration_ms as number);
  const etaMs =
    durations.length > 0 && remaining > 0
      ? ((durations.reduce((a, b) => a + b, 0) / durations.length) * remaining) /
        Math.max(1, runningUserCount)
      : null;

  return {
    total: trials.length,
    finished,
    failed,
    runningModel: runningUser?.model_id ?? null,
    baselineRunning: !runningUser && running.some((t) => t.is_baseline),
    algoTotal: user.length,
    algoIndex: Math.min(user.length, userFinished + 1),
    etaMs,
    status,
    firstTrialError: trials.find((t) => t.status === 'failed' && t.error)?.error ?? null,
  };
}

export function isRunPending(status: RunStatus | undefined): boolean {
  return status === 'queued' || status === 'running';
}

export function useRunProgress(runId: string) {
  const run = useQuery({
    queryKey: ['runs', runId],
    queryFn: () => runsApi.get(runId),
    enabled: !!runId,
    // Keep polling while the run is unknown (e.g. a transient error).
    refetchInterval: (q) =>
      q.state.data === undefined || isRunPending(q.state.data.status) ? 2000 : false,
  });
  const terminal = !!run.data && !isRunPending(run.data.status);
  const trials = useQuery({
    queryKey: ['runs', runId, 'trials', 'progress'],
    queryFn: () => runsApi.trials(runId),
    enabled: !!runId,
    refetchInterval: (q) => {
      const items = q.state.data?.items ?? [];
      if (items.length === 0) return terminal ? false : 1500;
      return items.some((t) => t.status === 'queued' || t.status === 'running')
        ? 1500
        : false;
    },
  });
  const progress = computeProgress(
    (trials.data?.items ?? []) as ProgressTrial[],
    run.data?.status ?? null,
  );
  const queryError = run.error ?? trials.error;
  return {
    ...progress,
    error: run.data?.error ?? null,
    queryError,
    /** Failed fetches so far (only relevant while queryError is set). */
    queryFailures: Math.max(run.errorUpdateCount, trials.errorUpdateCount),
    retry: () => {
      void run.refetch();
      void trials.refetch();
    },
  };
}
