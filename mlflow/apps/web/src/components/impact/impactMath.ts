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
 *
 * Decision optimizer additions (same formulas as the server's `runs/decision.py`):
 * T = value of a correct "no action" (adds N*(1-p)*(1-FPR)*T), and an optional
 * capacity: the most cases the rule may act on per month. The candidate rules
 * are the 0.01 threshold grid plus the "top 1%..100%" steps (`rank`), sorted by
 * threshold; the best one that fits the capacity is recommended.
 */
/** Threshold above any probability: "act on nobody" (used when a capacity leaves nothing else). */
export const NOBODY = 1.01;

/** Counts when acting on the top 1%, 2% ... of the holdout by score (exact at each threshold). */
export interface RankCounts {
  pct: number[];
  thresholds: number[];
  tp: number[];
  fp: number[];
}

export interface ThresholdCounts {
  thresholds: number[];
  tp: number[];
  fp: number[];
  rank?: RankCounts;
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
  /** Value of correctly not acting on a negative (default 0). */
  tnValue?: number;
  /** Most cases that can be acted on per month; absent or 0 means no limit. */
  capacity?: number;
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
  const { cases: n, value: v, actCost: c, missCost: m, success: s, tnValue: t = 0 } = inputs;
  const p = prevalence;
  return n * p * tpr * (s * v + m - c) - n * (1 - p) * fpr * c - n * p * m + n * (1 - p) * (1 - fpr) * t;
}

export interface ThresholdPoint {
  threshold: number;
  tpr: number;
  fpr: number;
  net: number;
  /** Share of all cases the rule acts on, 0..1. */
  share: number;
  /** Cases acted on per month. */
  contacts: number;
}

export interface Candidate {
  threshold: number;
  tp: number;
  fp: number;
}

/** Every rule the optimizer may pick: the grid plus the top-% steps, by threshold. */
export function candidates(counts: ThresholdCounts): Candidate[] {
  const seen = new Map<number, Candidate>();
  const add = (th: number[], tp: number[], fp: number[]) =>
    th.forEach((t, i) => {
      const key = Math.round(t * 1e4) / 1e4;
      if (!seen.has(key)) seen.set(key, { threshold: key, tp: tp[i], fp: fp[i] });
    });
  add(counts.thresholds, counts.tp, counts.fp);
  if (counts.rank) add(counts.rank.thresholds, counts.rank.tp, counts.rank.fp);
  return [...seen.values()].sort((a, b) => a.threshold - b.threshold);
}

/** Whether a rule that acts on `contacts` cases fits the capacity. */
export function fitsCapacity(contacts: number, capacity: number | undefined): boolean {
  return !capacity || capacity <= 0 || contacts <= capacity + 1e-9;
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
  /** Cases per month the numbers are scaled to. */
  cases: number;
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
  /** The rules the screen can show or select (grid plus top-% steps), by threshold. */
  candidates: Candidate[];
  /** Point of every candidate, same order. */
  allPoints: ThresholdPoint[];
  /** Whether acting on everyone fits the capacity. */
  everyoneFits: boolean;
  /** Whether the capacity (not the money) set the recommended threshold. */
  capacityBinding: boolean;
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
  const month = inputs.cases;
  const pointOf = (c: Candidate): ThresholdPoint => {
    const { tpr, fpr } = rate(c.tp, c.fp);
    const share = (c.tp + c.fp) / total;
    return { threshold: c.threshold, tpr, fpr, net: netValue(inputs, prevalence, tpr, fpr), share, contacts: share * month };
  };
  const cands = candidates(counts);
  const allPoints = cands.map(pointOf);
  const grid = new Set(counts.thresholds.map((t) => Math.round(t * 1e4) / 1e4));
  const points = allPoints.filter((p) => grid.has(p.threshold));
  const feasible = allPoints.filter((p) => fitsCapacity(p.contacts, inputs.capacity));
  const pool = feasible.length > 0 ? feasible : [pointOf({ threshold: NOBODY, tp: 0, fp: 0 })];
  // First maximum: on a tie the lower threshold (acting on more people) is kept.
  const best = pool.reduce((a, b) => (b.net > a.net + 1e-9 ? b : a));
  const unconstrained = allPoints.reduce((a, b) => (b.net > a.net + 1e-9 ? b : a));
  const nothing = netValue(inputs, prevalence, 0, 0);
  const everyone = netValue(inputs, prevalence, 1, 1);
  const baseline = counts.baseline ? (({ tpr, fpr }) => netValue(inputs, prevalence, tpr, fpr))(rate(counts.baseline.tp, counts.baseline.fp)) : null;
  const reference = Math.max(nothing, fitsCapacity(month, inputs.capacity) ? everyone : -Infinity, baseline ?? -Infinity);

  const tpBest = best.tpr * nPos;
  const fpBest = best.fpr * nNeg;
  const tpI = wilson(Math.round(tpBest), nPos);
  const fpI = wilson(Math.round(fpBest), nNeg);
  // Net is linear in (tpr, fpr): its extremes sit on the corners of the rectangle.
  const corners = [tpI.low, tpI.high].flatMap((t) => [fpI.low, fpI.high].map((f) => netValue(inputs, prevalence, t, f)));
  const range = { low: Math.min(...corners), high: Math.max(...corners) };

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
    cases: month,
    points,
    best,
    nothing,
    everyone,
    baseline,
    reference,
    gain: best.net - reference,
    gainVsNothing: best.net - nothing,
    candidates: cands,
    allPoints,
    everyoneFits: fitsCapacity(month, inputs.capacity),
    capacityBinding: !!inputs.capacity && inputs.capacity > 0 && best.net < unconstrained.net - 1e-9,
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

/** People per month in each outcome when acting at `point`. */
export function peopleAt(point: ThresholdPoint, prevalence: number, cases: number): ConfusionPeople {
  const pos = cases * prevalence;
  const neg = cases - pos;
  return { tp: pos * point.tpr, fn: pos * (1 - point.tpr), fp: neg * point.fpr, tn: neg * (1 - point.fpr) };
}

/** "Of 100 you act on, X are real" and "of 100 real cases you reach Y"; the first is null when nobody is acted on. */
export function plainRates(point: ThresholdPoint, prevalence: number): { ofHundredReal: number | null; reached: number } {
  const acted = point.share;
  return { ofHundredReal: acted > 0 ? (100 * prevalence * point.tpr) / acted : null, reached: 100 * point.tpr };
}
