import { describe, expect, it } from 'vitest';
import {
  emaPoints,
  extentOf,
  formatElapsed,
  formatTickValue,
  formatXValue,
  logTicks,
  pathOf,
  positivePoints,
} from './chartMath';

const pts = (...v: number[]) => v.map((value, step) => ({ step, value }));

describe('emaPoints', () => {
  it('returns the raw points when smoothing is 0', () => {
    const raw = pts(1, 2, 3);
    expect(emaPoints(raw, 0)).toBe(raw);
  });

  it('keeps a constant series constant (the start bias is removed)', () => {
    for (const p of emaPoints(pts(4, 4, 4, 4), 0.9)) expect(p.value).toBeCloseTo(4, 10);
  });

  it('averages with the past and keeps the steps', () => {
    const out = emaPoints(pts(0, 10), 0.5);
    expect(out.map((p) => p.step)).toEqual([0, 1]);
    expect(out[0]!.value).toBeCloseTo(0, 10);
    expect(out[1]!.value).toBeCloseTo(5 / 0.75, 10);
  });

  it('clamps the weight below 1', () => {
    const out = emaPoints(pts(1, 3), 5);
    expect(Number.isFinite(out[1]!.value)).toBe(true);
  });
});

describe('log scale helpers', () => {
  it('drops zero and negative values', () => {
    expect(positivePoints(pts(1, 0, -2, 3)).map((p) => p.value)).toEqual([1, 3]);
  });

  it('extent on a log axis uses log10 of the positive values only', () => {
    const e = extentOf([{ label: 'a', points: pts(100, 0, 0.01) }], true)!;
    expect(e.yMin).toBeCloseTo(-2, 10);
    expect(e.yMax).toBeCloseTo(2, 10);
    expect(extentOf([{ label: 'a', points: pts(0, -1) }], true)).toBeNull();
  });

  it('a flat series on a log axis still has a range', () => {
    const e = extentOf([{ label: 'a', points: pts(10, 10) }], true)!;
    expect(e.yMax).toBeGreaterThan(e.yMin);
  });

  it('breaks nothing when a path skips non-positive points', () => {
    const e = extentOf([{ label: 'a', points: pts(1, 0, 10) }], true)!;
    const d = pathOf(pts(1, 0, 10), e, true);
    expect(d.split('L')).toHaveLength(2);
    expect(d).not.toContain('NaN');
  });

  it('ticks on powers of ten when the range spans decades', () => {
    expect(logTicks(-3, 3)).toEqual([-3, -1, 1, 3]);
    expect(logTicks(0, 2)).toEqual([0, 1, 2]);
  });

  it('falls back to round ticks inside one decade', () => {
    const t = logTicks(-0.6, -0.1);
    expect(t.length).toBeGreaterThan(0);
    expect(t.every((v) => v >= -0.6 && v <= -0.1)).toBe(true);
  });

  it('formats tick values compactly', () => {
    expect(formatTickValue(0.001)).toBe('0.001');
    expect(formatTickValue(1000)).toBe('1000');
    expect(formatTickValue(1e-5)).toBe('1e-5');
    expect(formatTickValue(2e6)).toBe('2e6');
    expect(formatTickValue(0)).toBe('0');
  });
});

describe('x axis formatting', () => {
  it('prints steps as they are', () => {
    expect(formatXValue(12, 'step')).toBe('12');
  });

  it('prints elapsed seconds compactly', () => {
    expect(formatElapsed(0)).toBe('0s');
    expect(formatElapsed(45)).toBe('45s');
    expect(formatElapsed(185)).toBe('3m 05s');
    expect(formatElapsed(7800)).toBe('2h 10m');
    expect(formatXValue(60, 'relative')).toBe('1m 00s');
  });

  it('prints the clock time, with the date when the span is over a day', () => {
    const t = new Date(2026, 0, 2, 13, 5, 9).getTime();
    expect(formatXValue(t, 'time', 60_000)).toBe('13:05:09');
    expect(formatXValue(t, 'time', 3 * 86_400_000)).toBe('01-02 13:05');
  });
});
