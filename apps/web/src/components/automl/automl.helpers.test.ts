import { describe, expect, it } from 'vitest';
import type { InsightRow } from '@/api/automl';
import type { ModelSelection } from '@/api/types';
import { trainBlocker, selectionFromEntries } from '../AlgorithmsStep.helpers';
import {
  effectiveBudget,
  frontierFigure,
  isCut,
  layers,
  MAX_COMPARE,
  modeOf,
  paramText,
  parseBudget,
  picksAlgorithms,
  togglePick,
  withAutoml,
  withImbalance,
} from './automl.helpers';

const base: ModelSelection = { mode: 'compare', models: [] };

describe('selection helpers', () => {
  it('stores Manual without budgets as nothing', () => {
    const on = withAutoml(base, { mode: 'autopilot', max_models: 10 });
    expect(on.automl).toEqual({ mode: 'autopilot', max_models: 10 });
    const off = withAutoml(on, { mode: 'manual' });
    expect(off.automl).toBeUndefined();
    expect(modeOf(off)).toBe('manual');
    expect(picksAlgorithms(on)).toBe(true);
  });

  it('keeps Manual when it has a budget', () => {
    expect(withAutoml(base, { mode: 'manual', max_minutes: 5 }).automl).toEqual({ mode: 'manual', max_minutes: 5 });
  });

  it('removes imbalance for "none"', () => {
    const on = withImbalance(base, { method: 'smote', ratio: 0.5 });
    expect(on.imbalance).toEqual({ method: 'smote', ratio: 0.5 });
    expect(withImbalance(on, { method: 'none' }).imbalance).toBeUndefined();
  });

  it('survives selectionFromEntries and lifts the "no algorithm" blocker', () => {
    const sel = withImbalance(withAutoml(base, { mode: 'quick' }), { method: 'class_weight' });
    const next = selectionFromEntries(sel, []);
    expect(next.automl?.mode).toBe('quick');
    expect(next.imbalance?.method).toBe('class_weight');
    expect(trainBlocker('classification', next, 1000)).toBeNull();
    expect(trainBlocker('classification', selectionFromEntries(base, []), 1000)).toBe('algorithms.step.reasonNone');
  });
});

describe('budgets', () => {
  it('parses whole numbers inside the range', () => {
    expect(parseBudget('', 1, 100)).toBeNull();
    expect(parseBudget(' 12 ', 1, 100)).toBe(12);
    expect(parseBudget('0', 1, 100)).toBe('invalid');
    expect(parseBudget('101', 1, 100)).toBe('invalid');
    expect(parseBudget('3.5', 1, 100)).toBe('invalid');
    expect(parseBudget('-2', 1, 100)).toBe('invalid');
  });

  it('applies the account cap', () => {
    expect(effectiveBudget(null, 30)).toBe(30);
    expect(effectiveBudget(50, 30)).toBe(30);
    expect(effectiveBudget(10, 30)).toBe(10);
    expect(effectiveBudget(50, null)).toBe(50);
    expect(isCut(null, 30)).toBe(true);
    expect(isCut(10, 30)).toBe(false);
    expect(isCut(10, null)).toBe(false);
  });
});

describe('compare picks', () => {
  it('toggles and stops at six', () => {
    let picks: string[] = [];
    for (let i = 0; i < 9; i++) picks = togglePick(picks, `t${i}`);
    expect(picks).toHaveLength(MAX_COMPARE);
    expect(togglePick(picks, 't0')).not.toContain('t0');
  });
});

describe('blueprint layers', () => {
  const node = (id: string) => ({ id, kind: 'transform' as const, label: id, cls: id, module: '', params: {}, columns: null });
  it('puts parallel branches in one layer', () => {
    const out = layers({
      nodes: ['a', 'b', 'c', 'd'].map(node),
      edges: [
        { source: 'a', target: 'b' },
        { source: 'a', target: 'c' },
        { source: 'b', target: 'd' },
        { source: 'c', target: 'd' },
      ],
    });
    expect(out.map((l) => l.map((n) => n.id))).toEqual([['a'], ['b', 'c'], ['d']]);
  });

  it('does not loop on a cycle', () => {
    const out = layers({
      nodes: ['a', 'b'].map(node),
      edges: [
        { source: 'a', target: 'b' },
        { source: 'b', target: 'a' },
      ],
    });
    expect(out.flat()).toHaveLength(2);
  });
});

describe('paramText and figure', () => {
  it('shortens long values', () => {
    expect(paramText(null)).toBe('-');
    expect(paramText(3)).toBe('3');
    expect(paramText({ a: 'x'.repeat(200) }).length).toBeLessThanOrEqual(80);
  });

  it('splits the frontier from the rest', () => {
    const row = (id: string, cv: number, ms: number, front: boolean) =>
      ({ trial_id: id, name: id, cv, latency_ms_1k: ms, frontier_latency: front }) as unknown as InsightRow;
    const fig = frontierFigure([row('a', 0.9, 10, true), row('b', 0.8, 20, false), row('c', 0.7, null as unknown as number, false)], {
      x: 'x',
      y: 'y',
      frontier: 'f',
      others: 'o',
    });
    expect(fig.data).toHaveLength(2);
    expect((fig.data[0] as { x: number[] }).x).toEqual([20]);
    expect((fig.data[1] as { x: number[] }).x).toEqual([10]);
  });
});
