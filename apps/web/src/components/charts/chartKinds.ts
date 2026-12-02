/**
 * Chart kinds worth putting side by side for every model of a run. Kinds that
 * look the same for all models (class balance, decomposition, ACF) or that
 * refit the model many times (learning, elbow and silhouette curves) are left
 * out: they stay on each model's own page.
 */
import type { TaskType } from '@/api/types';

const GRID_KINDS: Record<string, string[]> = {
  classification: [
    'confusion_matrix',
    'roc_curve',
    'pr_curve',
    'feature_importance',
    'calibration_curve',
    'threshold_curve',
    'lift_curve',
    'gain_curve',
    'permutation_importance',
  ],
  regression: [
    'prediction_error',
    'residuals',
    'residuals_distribution',
    'feature_importance',
    'permutation_importance',
  ],
  time_series: ['forecast', 'residual_diagnostics'],
  anomaly: ['score_distribution', 'anomaly_map'],
  clustering: ['silhouette_plot', 'cluster_distribution', 'embedding_2d'],
};

/** Kinds the Charts view offers for `task` (empty for an unknown task). */
export function chartKindsFor(task: TaskType | string | null | undefined): string[] {
  return task ? (GRID_KINDS[task] ?? []) : [];
}

/** `kind` when the task offers it, else the task's first kind. */
export function resolveChartKind(task: TaskType | string | null | undefined, kind: string | null): string | null {
  const kinds = chartKindsFor(task);
  return kind && kinds.includes(kind) ? kind : (kinds[0] ?? null);
}

/** How many charts the model page draws before "see all". */
export const KEY_CHART_COUNT = 4;

/** The kinds drawn up front: the task's grid kinds this model can make, in grid order. */
export function keyChartKinds(task: string | null | undefined, available: readonly string[]): string[] {
  const offered = chartKindsFor(task);
  const can = new Set(available);
  const kinds = available.length ? offered.filter((k) => can.has(k)) : offered;
  return kinds.slice(0, KEY_CHART_COUNT);
}
