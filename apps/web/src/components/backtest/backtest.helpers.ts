import type { Backtest, BacktestTarget, VerdictStatus } from '@/api/backtest';
import type { ChipTone } from '@/components/deploy/StatusChip';

export const VERDICT_TONE: Record<VerdictStatus, ChipTone> = {
  better: 'success',
  as_good: 'success',
  worse: 'danger',
  unclear: 'warn',
};

export function isActive(job: Backtest | undefined): boolean {
  return job?.status === 'queued' || job?.status === 'running';
}

/** Stable cache key of the model a check is for. */
export function targetKey(t: BacktestTarget): string {
  return t.kind === 'trial' ? `trial:${t.runId}:${t.trialId}` : `deployment:${t.deploymentId}`;
}

/** Metrics in 0..1 shown as a percentage; the rest as plain numbers. */
const FRACTION = new Set(['Accuracy', 'AUC', 'PR-AUC', 'F1', 'Recall', 'Prec.', 'MAPE', 'SMAPE']);

export function isFraction(metric: string): boolean {
  return FRACTION.has(metric);
}

/** Only a finished check that compared something can start a retrain. */
export function canRetrain(job: Backtest | undefined): boolean {
  return job?.status === 'succeeded' && !!job.result && !job.retrain;
}

/** Warnings worth a line: the code is translated, its params interpolated. */
export function warningParams(params: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params)) out[k] = Array.isArray(v) ? v.join(', ') : v;
  return out;
}
