/** Bounds of the Bagging / Boosting estimator count (the API enforces the same range). */
export const MIN_ESTIMATORS = 2;
export const MAX_ESTIMATORS = 200;

/** Whole number inside [MIN_ESTIMATORS, MAX_ESTIMATORS]; junk falls back to the minimum. */
export function clampEstimators(raw: number): number {
  if (!Number.isFinite(raw)) return MIN_ESTIMATORS;
  return Math.min(MAX_ESTIMATORS, Math.max(MIN_ESTIMATORS, Math.trunc(raw)));
}
