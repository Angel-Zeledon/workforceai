/** `GET /runs/{run}/trials/{trial}/gains`: the holdout sorted by score, in tenths. */
export interface GainsGroup {
  /** Share of the rows before / after this group (0..1), highest scores first. */
  share_from: number;
  share_to: number;
  rows: number;
  positives: number;
  /** Observed rate of the class in this group. */
  rate: number;
  /** The model's average probability in this group. */
  mean_score: number;
  /** Share of all positives found by acting on the groups so far. */
  captured: number | null;
  /** `rate` over the overall rate: how many times better than picking at random. */
  lift: number | null;
}

export interface TrialGains {
  positive_class: string;
  classes: string[];
  rows_scored: number;
  rows_total: number;
  holdout_period: { test_from: string; test_to: string; column: string } | null;
  rows: number;
  positives: number;
  base_rate: number | null;
  brier: number | null;
  /** Average gap, in probability points (0..1), between what it says and what happens. */
  calibration_gap: number | null;
  mean_score: number | null;
  groups: GainsGroup[];
}

/** Probabilities off by more than this (5 points) are worth calibrating. */
export const CALIBRATION_GAP_WARN = 0.05;
