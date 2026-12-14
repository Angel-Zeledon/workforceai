import { describe, expect, it } from 'vitest';
import {
  NOBODY,
  candidates,
  classificationImpact,
  errorImpact,
  mergeLabels,
  netValue,
  peopleAt,
  plainRates,
  wilson,
  type ThresholdCounts,
} from './impactMath';

// 100 holdout rows: 10 positives, 90 negatives.
const counts: ThresholdCounts = {
  thresholds: [0, 0.5, 1],
  tp: [10, 8, 0],
  fp: [90, 18, 0],
  n_pos: 10,
  n_neg: 90,
  baseline: { tp: 0, fp: 0 },
};
// 1000 cases a month, a catch is worth 100, contacting costs 5, a miss costs 20.
const inputs = { cases: 1000, value: 100, actCost: 5, missCost: 20, success: 1 };

describe('classification impact (worked by hand)', () => {
  it('prices each rule', () => {
    // nothing: 100 positives missed * 20
    expect(netValue(inputs, 0.1, 0, 0)).toBeCloseTo(-2000);
    // everyone: 100*(100-5) - 900*5 - 0 misses = 5000
    expect(netValue(inputs, 0.1, 1, 1)).toBeCloseTo(5000);
    // threshold .5: 80*115 - 180*5 - 20 misses*20 = 9200 - 900 - ... = 6300
    expect(netValue(inputs, 0.1, 0.8, 0.2)).toBeCloseTo(6300);
  });

  it('picks the best threshold and compares with the references', () => {
    const r = classificationImpact(counts, inputs)!;
    expect(r.best.threshold).toBe(0.5);
    expect(r.nothing).toBeCloseTo(-2000);
    expect(r.everyone).toBeCloseTo(5000);
    expect(r.baseline).toBeCloseTo(-2000);
    expect(r.reference).toBeCloseTo(5000);
    expect(r.gain).toBeCloseTo(1300);
    expect(r.gainVsNothing).toBeCloseTo(8300);
  });

  it('shows the confusion in people per month', () => {
    const c = classificationImpact(counts, inputs)!.confusion;
    expect([c.tp, c.fn, c.fp, c.tn].map(Math.round)).toEqual([80, 20, 180, 720]);
  });

  it('a success rate below 1 lowers the value of a catch only', () => {
    const r = classificationImpact(counts, { ...inputs, success: 0.5 })!;
    // 80*(50+20-5) - 180*5 - 2000 = 5200 - 900 - 2000
    expect(r.best.net).toBeCloseTo(2300);
  });

  it('range brackets the estimate and warns on a small holdout', () => {
    const r = classificationImpact(counts, inputs)!;
    expect(r.range.low).toBeLessThan(r.best.net);
    expect(r.range.high).toBeGreaterThan(r.best.net);
    expect(r.warnings).toEqual(expect.arrayContaining(['small_holdout', 'few_positives']));
  });

  it('has nothing to say without positives', () => {
    expect(classificationImpact({ ...counts, n_pos: 0 }, inputs)).toBeNull();
  });
});

describe('wilson', () => {
  it('matches the textbook interval for 5 of 10', () => {
    const w = wilson(5, 10);
    expect(w.low).toBeCloseTo(0.2366, 3);
    expect(w.high).toBeCloseTo(0.7634, 3);
  });
  it('is everything when nothing was observed', () => {
    expect(wilson(0, 0)).toEqual({ low: 0, high: 1 });
  });
});

describe('error impact', () => {
  const model = { n: 4, sum_over: 3, sum_over_sq: 5, sum_under: 3, sum_under_sq: 9, n_over: 2, n_under: 1 };
  const base = { n: 4, sum_over: 0, sum_over_sq: 0, sum_under: 12, sum_under_sq: 40, n_over: 0, n_under: 4 };
  it('prices over and under estimation', () => {
    const r = errorImpact(model, base, { cases: 100, overCost: 2, underCost: 5 })!;
    expect(r.model.perCase).toBeCloseTo(5.25); // (2*3 + 5*3) / 4
    expect(r.model.monthly).toBeCloseTo(525);
    expect(r.baseline.monthly).toBeCloseTo(1500); // 5*12/4 * 100
    expect(r.saving).toBeCloseTo(975);
    expect(r.savingRange.low).toBeLessThan(r.saving);
    expect(r.warnings).toEqual(['small_holdout']);
  });
  it('is null with no rows', () => {
    expect(errorImpact({ ...model, n: 0 }, base, { cases: 1, overCost: 1, underCost: 1 })).toBeNull();
  });
});

describe('mergeLabels', () => {
  it('joins labels of lines that coincide and keeps distant ones apart', () => {
    expect(
      mergeLabels([
        { y: 200, label: 'Do nothing' },
        { y: 20, label: 'Act on everyone' },
        { y: 201, label: 'Baseline model' },
      ]),
    ).toEqual([
      { y: 20, label: 'Act on everyone' },
      { y: 200, label: 'Do nothing · Baseline model' },
    ]);
  });
});

describe('decision optimizer: value of a correct pass, capacity, top-% steps', () => {
  // Top 5% and 10% of the 100 holdout rows, exact at their thresholds.
  const withRank: ThresholdCounts = { ...counts, rank: { pct: [5, 10], thresholds: [0.8, 0.7], tp: [4, 6], fp: [1, 4] } };

  it('adds the value of correctly leaving someone alone', () => {
    // 900 negatives left alone * 2 on top of the do-nothing misses
    expect(netValue({ ...inputs, tnValue: 2 }, 0.1, 0, 0)).toBeCloseTo(-2000 + 1800);
    // acting on everyone leaves nobody alone: unchanged
    expect(netValue({ ...inputs, tnValue: 2 }, 0.1, 1, 1)).toBeCloseTo(5000);
    expect(classificationImpact(counts, { ...inputs, tnValue: 2 })!.nothing).toBeCloseTo(-200);
  });

  it('merges the grid and the top-% steps by threshold', () => {
    expect(candidates(withRank).map((c) => c.threshold)).toEqual([0, 0.5, 0.7, 0.8, 1]);
  });

  it('without a capacity the money alone decides', () => {
    const r = classificationImpact(withRank, inputs)!;
    expect(r.best.threshold).toBe(0.5);
    expect(r.capacityBinding).toBe(false);
    expect(r.everyoneFits).toBe(true);
  });

  it('a capacity picks the best rule that fits, and says it binds', () => {
    const r = classificationImpact(withRank, { ...inputs, capacity: 100 })!;
    expect(r.best.threshold).toBe(0.7);
    expect(r.best.contacts).toBeCloseTo(100);
    expect(r.best.net).toBeCloseTo(4700);
    expect(r.capacityBinding).toBe(true);
    expect(r.everyoneFits).toBe(false);
    // acting on everyone is not an option the model must beat when it does not fit
    expect(r.reference).toBeCloseTo(Math.max(r.nothing, r.baseline ?? -Infinity));
  });

  it('a tiny capacity means acting on nobody', () => {
    const r = classificationImpact(counts, { ...inputs, cases: 1_000_000, capacity: 1 })!;
    // the top cut-off (1.0) already acts on nobody, so it fits any capacity
    expect(r.best.contacts).toBe(0);
    expect(NOBODY).toBeGreaterThan(1);
  });

  it('says it in people and plain rates', () => {
    const r = classificationImpact(withRank, inputs)!;
    const p = peopleAt(r.best, r.prevalence, r.cases);
    expect([p.tp, p.fp, p.fn, p.tn].map(Math.round)).toEqual([80, 180, 20, 720]);
    // 8 of the 26 acted on are real: about 31 of every 100
    expect(plainRates(r.best, r.prevalence).ofHundredReal).toBeCloseTo((100 * 8) / 26);
    expect(plainRates(r.best, r.prevalence).reached).toBeCloseTo(80);
  });
});
