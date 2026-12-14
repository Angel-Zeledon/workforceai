/** Forecast lab: the backtest of a trained forecasting model. Nothing is stored. */
import { api } from '@/api/client';

export interface BacktestRequest {
  /** Past windows to test, 2 to 6. */
  windows?: number;
  /** Share of real values the band should hold (0.5 to 0.99). */
  coverage?: number;
}

export interface BacktestWindow {
  index: number;
  start: string;
  end: string;
  mae: number | null;
  mape: number | null;
  bias: number | null;
  /** 0..1 share of the real values inside the band. */
  coverage: number | null;
  dates: string[];
  actual: Array<number | null>;
  forecast: Array<number | null>;
  lower: Array<number | null>;
  upper: Array<number | null>;
}

export interface BacktestFuture {
  available: boolean;
  /** Why there is no future forecast (`future_needs_covariates`, `future_failed`). */
  reason_code?: string;
  dates?: string[];
  forecast?: Array<number | null>;
  lower?: Array<number | null>;
  upper?: Array<number | null>;
}

export interface BacktestSummary {
  mae: number | null;
  mape: number | null;
  bias: number | null;
  coverage: number | null;
}

/** One series' backtest (the whole answer for a single series). */
export interface BacktestSeries {
  history: { dates: string[]; values: Array<number | null> };
  windows_detail: BacktestWindow[];
  summary: BacktestSummary;
  future: BacktestFuture;
}

export interface BacktestHierarchy {
  series_used: string[];
  share_of_total_pct: number | null;
  /** `bottom_up_sum`, `hierarchy_single_series` or `hierarchy_unaligned`. */
  note_code: string;
  windows: Array<{
    index: number;
    start: string;
    end: string;
    sum_of_series: number | null;
    total_actual: number | null;
    gap_pct: number | null;
  }>;
  sum_of_series?: number | null;
  total_actual?: number | null;
  /** Signed: positive when the sum of the series was above the real total. */
  gap_pct: number | null;
  future_sum?: { dates: string[]; forecast: Array<number | null> };
}

interface BacktestBase {
  fh: number;
  windows: number;
  coverage_target: number;
  interval_method: 'model' | 'empirical';
  seasonal_period: number | null;
  target: string;
  summary: BacktestSummary;
}

export type BacktestResult =
  | (BacktestBase & BacktestSeries & { mode: 'single' })
  | (BacktestBase & {
      mode: 'panel';
      series: Array<BacktestSeries & { series: string }>;
      skipped: Array<{ series: string; reason_code: string }>;
      hierarchy: BacktestHierarchy;
    });

export const forecastLabApi = {
  backtest: (runId: string, trialId: string, body: BacktestRequest) =>
    api
      .post<BacktestResult>(
        `/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(trialId)}/forecast/backtest`,
        body,
      )
      .then((r) => r.data),
};
