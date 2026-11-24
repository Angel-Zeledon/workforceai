/**
 * Impact calculator math. Pure functions of the holdout counts the API
 * returns and the numbers the person typed; no formatting, no React.
 *
 * Classification, per month, with N cases, prevalence p (the holdout's share
 * of positives), TPR/FPR at a threshold, s = success rate of the action,
 * V = value of catching a true positive, C = cost of acting on one person,
 * M = cost of a miss (a real positive nobody acted on):
 *
 *   net = N*p*TPR*(s*V + M - C) - N*(1-p)*FPR*C - N*p*M
 *
 * Doing nothing is -N*p*M; acting on everyone is N*p*(s*V - C) - N*(1-p)*C.
 */

export interface ThresholdCounts {
  thresholds: number[];
  tp: number[];
  fp: number[];
  n_pos: number;
  n_neg: number;
  baseline: { tp: number; fp: number } | null;
}

export interface ErrorSums {
  n: number;
  sum_over: number;
  sum_over_sq: number;
  sum_under: number;
  sum_under_sq: number;
  n_over: number;
  n_under: number;
}

/** `GET /runs/:id/trials/:id/impact`: the holdout aggregated, never rows. */
export interface TrialImpact {
  task: string;
  kind: 'classification' | 'regression' | 'forecast';
  rows_scored: number;
  rows_total: number;
  classification?: ThresholdCounts & { classes: string[]; positive_class: string };
  errors?: { model: ErrorSums; baseline: ErrorSums; baseline_kind: 'mean' | 'naive' };
}

export interface ClassificationInputs {
  /** Cases per month the model would score. */
  cases: number;
  /** Value of catching a true positive. */
  value: number;
  /** Cost of acting on one person (contact, offer). */
  actCost: number;
  /** Cost of a miss: a true positive nobody acted on. */
  missCost: number;
  /** Share of acted-on positives where the action works, 0..1. */
  success: number;
}

export interface ErrorInputs {
  /** Predictions (or forecast periods) per month. */
  cases: number;
  /** Cost per unit of over-estimating. */
  overCost: number;
  /** Cost per unit of under-estimating. */
  underCost: number;
}

export interface Interval {
  low: number;
  high: number;
}

/** 95% Wilson score interval of a proportion `k / n` (all of 0..1 when n = 0). */
export function wilson(k: number, n: number, z = 1.96): Interval {
  if (n <= 0) return { low: 0, high: 1 };
  const p = k / n;
  const z2 = z * z;
  const denom = 1 + z2 / n;
  const centre = (p + z2 / (2 * n)) / denom;
  const half = (z * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n))) / denom;
  return { low: Math.max(0, centre - half), high: Math.min(1, centre + half) };
}

/** Net monthly value of a rule that catches `tpr` of positives and acts on `fpr` of negatives. */
export function netValue(inputs: ClassificationInputs, prevalence: number, tpr: number, fpr: number): number {
  const { cases: n, value: v, actCost: c, missCost: m, success: s } = inputs;
  const p = prevalence;
  return n * p * tpr * (s * v + m - c) - n * (1 - p) * fpr * c - n * p * m;
}

export interface ThresholdPoint {
  threshold: number;
  tpr: number;
  fpr: number;
  net: number;
}

export interface ConfusionPeople {
  /** People per month: acted on and positive. */
  tp: number;
  /** Acted on and negative. */
  fp: number;
  /** Positive, not acted on. */
  fn: number;
  /** Negative, not acted on. */
  tn: number;
}

export interface ClassificationImpact {
  prevalence: number;
  points: ThresholdPoint[];
  best: ThresholdPoint;
  nothing: number;
  everyone: number;
  /** The run's baseline model, or `null` when it left none. */
  baseline: number | null;
  /** Best of do-nothing / act-on-everyone / baseline: the bar the model must clear. */
  reference: number;
  /** Net at the best threshold minus `reference`. */
  gain: number;
  /** Net at the best threshold minus doing nothing. */
  gainVsNothing: number;
  range: Interval;
  confusion: ConfusionPeople;
  /** Why the numbers are loose, if they are. */
  warnings: Array<'small_holdout' | 'few_positives' | 'few_negatives' | 'wide_range'>;
}

/** Holdouts smaller than this get a plain warning. */
export const SMALL_HOLDOUT = 200;
/** Fewer positives (or negatives) than this make a rate shaky. */
export const FEW_CLASS_ROWS = 30;

export function classificationImpact(counts: ThresholdCounts, inputs: ClassificationInputs): ClassificationImpact | null {
  const { n_pos: nPos, n_neg: nNeg } = counts;
  const total = nPos + nNeg;
  if (total <= 0 || nPos <= 0 || counts.thresholds.length === 0) return null;
  const prevalence = nPos / total;
  const rate = (tp: number, fp: number) => ({ tpr: tp / nPos, fpr: nNeg > 0 ? fp / nNeg : 0 });
  const points: ThresholdPoint[] = counts.thresholds.map((threshold, i) => {
    const { tpr, fpr } = rate(counts.tp[i], counts.fp[i]);
    return { threshold, tpr, fpr, net: netValue(inputs, prevalence, tpr, fpr) };
  });
  // First maximum: on a tie the lower threshold (acting on more people) is kept.
  const best = points.reduce((a, b) => (b.net > a.net + 1e-9 ? b : a));
  const nothing = netValue(inputs, prevalence, 0, 0);
  const everyone = netValue(inputs, prevalence, 1, 1);
  const baseline = counts.baseline ? (({ tpr, fpr }) => netValue(inputs, prevalence, tpr, fpr))(rate(counts.baseline.tp, counts.baseline.fp)) : null;
  const reference = Math.max(nothing, everyone, baseline ?? -Infinity);

  const i = points.indexOf(best);
  const tpI = wilson(counts.tp[i], nPos);
  const fpI = wilson(counts.fp[i], nNeg);
  // Net is linear in (tpr, fpr): its extremes sit on the corners of the rectangle.
  const corners = [tpI.low, tpI.high].flatMap((t) => [fpI.low, fpI.high].map((f) => netValue(inputs, prevalence, t, f)));
  const range = { low: Math.min(...corners), high: Math.max(...corners) };

  const month = inputs.cases;
  const pos = month * prevalence;
  const neg = month - pos;
  const confusion = {
    tp: pos * best.tpr,
    fn: pos * (1 - best.tpr),
    fp: neg * best.fpr,
    tn: neg * (1 - best.fpr),
  };
  const warnings: ClassificationImpact['warnings'] = [];
  if (total < SMALL_HOLDOUT) warnings.push('small_holdout');
  if (nPos < FEW_CLASS_ROWS) warnings.push('few_positives');
  if (nNeg < FEW_CLASS_ROWS) warnings.push('few_negatives');
  if (best.net !== 0 && range.high - range.low > 2 * Math.abs(best.net)) warnings.push('wide_range');
  return {
    prevalence,
    points,
    best,
    nothing,
    everyone,
    baseline,
    reference,
    gain: best.net - reference,
    gainVsNothing: best.net - nothing,
    range,
    confusion,
    warnings,
  };
}

export interface ErrorSide {
  /** Monthly cost of the model's (or baseline's) errors. */
  monthly: number;
  /** Mean cost per prediction. */
  perCase: number;
  range: Interval;
  overUnits: number;
  underUnits: number;
}

export interface ErrorImpact {
  model: ErrorSide;
  baseline: ErrorSide;
  /** What the model saves per month against the baseline (negative: it costs more). */
  saving: number;
  /** Conservative: model at its worst against the baseline at its best, and the reverse. */
  savingRange: Interval;
  n: number;
  warnings: Array<'small_holdout'>;
}

function errorSide(s: ErrorSums, inputs: ErrorInputs): ErrorSide {
  const { overCost: a, underCost: b, cases } = inputs;
  const n = s.n;
  const mean = (a * s.sum_over + b * s.sum_under) / n;
  // A row is never over and under at once, so E[c^2] = a^2 E[o^2] + b^2 E[u^2].
  const variance = Math.max(0, (a * a * s.sum_over_sq + b * b * s.sum_under_sq) / n - mean * mean);
  const half = 1.96 * Math.sqrt(variance / n);
  return {
    monthly: cases * mean,
    perCase: mean,
    range: { low: cases * Math.max(0, mean - half), high: cases * (mean + half) },
    overUnits: s.sum_over / n,
    underUnits: s.sum_under / n,
  };
}

export function errorImpact(model: ErrorSums, baseline: ErrorSums, inputs: ErrorInputs): ErrorImpact | null {
  if (model.n <= 0 || baseline.n <= 0) return null;
  const m = errorSide(model, inputs);
  const b = errorSide(baseline, inputs);
  return {
    model: m,
    baseline: b,
    saving: b.monthly - m.monthly,
    savingRange: { low: b.range.low - m.range.high, high: b.range.high - m.range.low },
    n: model.n,
    warnings: model.n < FEW_CLASS_ROWS ? ['small_holdout'] : [],
  };
}

/** Labels whose lines are closer than a text line become one label ("A · B"). */
export function mergeLabels(items: Array<{ y: number; label: string }>, gap = 12): Array<{ y: number; label: string }> {
  const sorted = [...items].sort((p, q) => p.y - q.y);
  const out: Array<{ y: number; label: string }> = [];
  for (const it of sorted) {
    const last = out[out.length - 1];
    if (last && it.y - last.y < gap) last.label = `${last.label} · ${it.label}`;
    else out.push({ ...it });
  }
  return out;
}
