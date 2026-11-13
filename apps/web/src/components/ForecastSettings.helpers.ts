import type { FoldStrategy, ForecastSettings } from '@/api/types';

/** Mirrors services/api/pycaret_server/api/model_selection.py. */
export const DEFAULT_FH = 12;
export const DEFAULT_FORECAST_FOLDS = 3;
export const DEFAULT_FOLD_STRATEGY: FoldStrategy = 'expanding';
export const FH_RANGE = { min: 1, max: 500 } as const;
export const FORECAST_FOLDS_RANGE = { min: 2, max: 10 } as const;

export type ResolvedForecast = Required<ForecastSettings>;

/** Stored settings with the server defaults filled in. */
export function resolveForecast(f: ForecastSettings | undefined): ResolvedForecast {
  return {
    fh: f?.fh ?? DEFAULT_FH,
    fold: f?.fold ?? DEFAULT_FORECAST_FOLDS,
    fold_strategy: f?.fold_strategy ?? DEFAULT_FOLD_STRATEGY,
  };
}

/** Fewest rows the series needs: the holdout and each fold take `fh` points,
 *  and at least one point must remain to train the first fold. */
export function minRowsForForecast(f: ResolvedForecast): number {
  return (f.fold + 1) * f.fh + 1;
}
