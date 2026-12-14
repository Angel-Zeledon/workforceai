/** Pure helpers of the "Suggest new columns" panel. */

import type {
  AutoFeCandidateResult,
  AutoFeJob,
  AutoFeResult,
  AutoFeVerdict,
  PipelineSpecStep,
} from '@/api/types';

export const ACTIVE_STATUSES = ['queued', 'running'] as const;

export function isActive(job: Pick<AutoFeJob, 'status'> | null | undefined): boolean {
  return !!job && (ACTIVE_STATUSES as readonly string[]).includes(job.status);
}

/** Only these tasks have a search (forecasting and clustering do not). */
export function supportsAutoFe(task: string | null | undefined): boolean {
  return task === 'classification' || task === 'regression';
}

/** 0..100 for the progress bar; the bar only moves forward with real counts. */
export function progressPercent(progress: AutoFeJob['progress'] | undefined): number {
  if (!progress || progress.total <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((progress.done / progress.total) * 100)));
}

/** "+0.023", "-0.004", "0.000": a gain in score units, always signed. */
export function formatGain(gain: number | null | undefined): string {
  if (gain === null || gain === undefined || !Number.isFinite(gain)) return '-';
  const rounded = Math.abs(gain) < 0.0005 ? 0 : gain;
  return `${rounded > 0 ? '+' : ''}${rounded.toFixed(3)}`;
}

export function formatScore(score: number | null | undefined): string {
  return score === null || score === undefined || !Number.isFinite(score) ? '-' : score.toFixed(3);
}

/** The candidates the search found worth keeping, in the order it measured them. */
export function helpfulIds(result: AutoFeResult | null | undefined): string[] {
  return (result?.candidates ?? []).filter((c) => c.status === 'helps').map((c) => c.candidate.id);
}

export const TONE: Record<AutoFeVerdict, string> = {
  helps: 'pill-success',
  neutral: 'pill-neutral',
  hurts: 'pill-danger',
  skipped: 'pill-neutral',
  failed: 'pill-danger',
};

/** A candidate can be ticked unless it was not measured or could not be. */
export function canKeep(c: AutoFeCandidateResult): boolean {
  return c.status !== 'skipped' && c.status !== 'failed';
}

/** Values the localised explanation of a measured candidate interpolates. */
export function explanationValues(
  c: AutoFeCandidateResult,
  baseline: number,
): Record<string, string | number> {
  return {
    before: formatScore(baseline),
    after: formatScore(baseline + (c.gain ?? 0)),
    gain: formatGain(c.gain),
    better: c.better_folds,
    folds: c.fold_gains.length,
  };
}

/** Steps the user keeps, appended after the current ones (ids already unique). */
export function appendKept(
  steps: PipelineSpecStep[],
  kept: PipelineSpecStep[],
): PipelineSpecStep[] {
  const have = new Set(steps.map((s) => s.id));
  return [...steps, ...kept.filter((s) => !have.has(s.id))];
}

/** Candidates a ticked set contains that a downloaded ONNX model cannot hold. */
export function onnxBlocked(
  result: AutoFeResult | null | undefined,
  selected: ReadonlySet<string>,
): string[] {
  return (result?.candidates ?? [])
    .filter((c) => selected.has(c.candidate.id) && !c.candidate.onnx_supported)
    .map((c) => c.candidate.id);
}

/** The most recent search of this dataset and target, to pick up after a reload. */
export function latestFor(
  jobs: AutoFeJob[] | undefined,
  dataSourceId: string | null,
  target: string | null,
): AutoFeJob | null {
  if (!jobs || !dataSourceId || !target) return null;
  return jobs.find((j) => j.data_source_id === dataSourceId && j.target === target) ?? null;
}
