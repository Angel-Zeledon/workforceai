import { describe, expect, it } from 'vitest';
import type { HpoAnalysis, HpoTrial } from '@/api/types';
import { axisEnd, curvesFigure, historyFigure, paretoFigure, paretoSplit, parallelModel, type HpoPlotLabels } from './hpoPlots';

const labels: HpoPlotLabels = { trial: 'Trial', best: 'Best', infeasible: 'Limit', step: 'Step', front: 'Front', others: 'Others' };

function trial(number: number, values: number[] | null, state: HpoTrial['state'] = 'complete'): HpoTrial {
  return { id: `t${number}`, study_id: 's', number, state, params: {}, values, metrics: {}, intermediate: {}, feasible: true, error: null };
}

describe('historyFigure', () => {
  const history: HpoAnalysis['history'] = [
    { number: 0, value: 0.5, best_so_far: 0.5, state: 'complete', feasible: true },
    { number: 1, value: null, best_so_far: 0.5, state: 'pruned' },
    { number: 2, value: 0.7, best_so_far: 0.7, state: 'complete', feasible: false },
  ];
  it('plots finished trials as dots and the best so far as a step line', () => {
    const fig = historyFigure(history, labels, 'AUC');
    const [dots, line] = fig.data as Array<Record<string, unknown[]>>;
    expect(dots?.x).toEqual([0, 2]);
    expect(dots?.y).toEqual([0.5, 0.7]);
    expect(line?.x).toEqual([0, 1, 2]);
    expect(line?.y).toEqual([0.5, 0.5, 0.7]);
    expect((line as unknown as { line: { shape: string } }).line.shape).toBe('hv');
  });
  it('colours a trial that breaks a limit differently', () => {
    const fig = historyFigure(history, labels);
    const colours = (fig.data[0] as { marker: { color: string[] } }).marker.color;
    expect(colours[0]).not.toBe(colours[1]);
  });
  it('copes with an empty study', () => {
    const fig = historyFigure([], labels);
    expect((fig.data[0] as { x: unknown[] }).x).toEqual([]);
  });
});

describe('curvesFigure', () => {
  it('sorts steps numerically and dots pruned trials', () => {
    const fig = curvesFigure(
      [
        { number: 0, state: 'complete', steps: { '10': 0.9, '2': 0.7, '1': 0.6 } },
        { number: 1, state: 'pruned', steps: { '1': 0.1 } },
      ],
      labels,
    );
    const [a, b] = fig?.data as Array<{ x: number[]; y: number[]; line: { dash: string }; mode: string }>;
    expect(a?.x).toEqual([1, 2, 10]);
    expect(a?.y).toEqual([0.6, 0.7, 0.9]);
    expect(b?.line.dash).toBe('dot');
    expect(b?.mode).toBe('markers');
  });
  it('returns null without intermediate values', () => {
    expect(curvesFigure([], labels)).toBeNull();
    expect(curvesFigure([{ number: 0, state: 'complete', steps: { x: 1 } }], labels)).toBeNull();
  });
});

describe('Pareto', () => {
  const all = [trial(0, [0.9, 30]), trial(1, [0.8, 10]), trial(2, [0.7, 40]), trial(3, null, 'pruned')];
  const front = [all[1]!, all[0]!];
  it('splits the front (ordered by the first goal) from the rest and ignores unfinished trials', () => {
    const { front: f, others } = paretoSplit(all, front);
    expect(f.map((t) => t.number)).toEqual([1, 0]);
    expect(others.map((t) => t.number)).toEqual([2]);
  });
  it('needs two goals', () => {
    expect(paretoFigure(all, front, [{ metric: 'AUC', direction: 'maximize' }], labels)).toBeNull();
  });
  it('draws two goals as a stepped front and axes named after the goals', () => {
    const fig = paretoFigure(all, front, [
      { metric: 'AUC', direction: 'maximize' },
      { metric: 'latency_ms', direction: 'minimize' },
    ], labels);
    const lay = fig?.layout as { xaxis: { title: { text: string } }; yaxis: { title: { text: string } } };
    expect(lay.xaxis.title.text).toBe('AUC');
    expect(lay.yaxis.title.text).toBe('latency_ms');
    expect((fig?.data[1] as { x: number[] }).x).toEqual([0.8, 0.9]);
  });
  it('colours by the third goal', () => {
    const three = [trial(0, [0.9, 30, 5]), trial(1, [0.8, 10, 9])];
    const fig = paretoFigure(three, three, [
      { metric: 'a', direction: 'maximize' },
      { metric: 'b', direction: 'minimize' },
      { metric: 'c', direction: 'minimize' },
    ], labels);
    expect((fig?.data[1] as { marker: { color: number[] } }).marker.color).toEqual([9, 5]);
  });
  it('returns null with no finished trial', () => {
    const goals = [{ metric: 'a', direction: 'maximize' as const }, { metric: 'b', direction: 'minimize' as const }];
    expect(paretoFigure([trial(0, null, 'fail')], [], goals, labels)).toBeNull();
  });
});

describe('parallelModel', () => {
  const parallel: HpoAnalysis['parallel'] = {
    params: ['lr', 'depth', 'kind'],
    rows: [
      { number: 0, params: { lr: 0.001, depth: 2, kind: 'a' }, value: 0.6, state: 'complete' },
      { number: 1, params: { lr: 0.1, depth: 8, kind: 'b' }, value: 0.9, state: 'complete' },
      { number: 2, params: { lr: 0.01, depth: 5, kind: 'a' }, value: null, state: 'pruned' },
    ],
  };
  it('adds the result as the last axis and classifies numeric against categorical axes', () => {
    const m = parallelModel(parallel, { maximize: true });
    expect(m.axes.map((a) => [a.name, a.kind])).toEqual([
      ['lr', 'numeric'],
      ['depth', 'numeric'],
      ['kind', 'categorical'],
      ['__result__', 'numeric'],
    ]);
  });
  it('normalises linearly, or on a log scale when the setting is searched that way', () => {
    const lin = parallelModel(parallel, { maximize: true });
    expect(lin.lines[2]?.at[0]).toBeCloseTo((0.01 - 0.001) / (0.1 - 0.001));
    const log = parallelModel(parallel, { maximize: true, logParams: ['lr'] });
    expect(log.lines[2]?.at[0]).toBeCloseTo(0.5);
    expect(log.axes[0]?.log).toBe(true);
  });
  it('places categories evenly and leaves a missing result empty', () => {
    const m = parallelModel(parallel, { maximize: true });
    expect(m.lines.map((l) => l.at[2])).toEqual([0, 1, 0]);
    expect(m.lines[2]?.at[3]).toBeNull();
    expect(m.lines[2]?.score).toBeNull();
  });
  it('scores and flags the best trial in the goal direction', () => {
    const up = parallelModel(parallel, { maximize: true });
    expect(up.lines.map((l) => l.score)).toEqual([0, 1, null]);
    expect(up.lines.map((l) => l.best)).toEqual([false, true, false]);
    const down = parallelModel(parallel, { maximize: false });
    expect(down.lines.map((l) => l.best)).toEqual([true, false, false]);
    expect(down.lines[0]?.score).toBe(1);
  });
  it('does not use a log scale for non-positive values', () => {
    const m = parallelModel({ params: ['x'], rows: [{ number: 0, params: { x: 0 }, value: 1, state: 'complete' }, { number: 1, params: { x: 2 }, value: 2, state: 'complete' }] }, { maximize: true, logParams: ['x'] });
    expect(m.axes[0]?.log).toBe(false);
  });
  it('handles one trial and no trials', () => {
    const one = parallelModel({ params: ['x'], rows: [{ number: 0, params: { x: 3 }, value: 1, state: 'complete' }] }, { maximize: true });
    expect(one.lines[0]?.at).toEqual([0.5, 0.5]);
    expect(one.lines[0]?.score).toBe(1);
    expect(parallelModel({ params: ['x'], rows: [] }, { maximize: true }).lines).toEqual([]);
  });
  it('labels axis ends', () => {
    const m = parallelModel(parallel, { maximize: true });
    expect(axisEnd(m.axes[0]!, true)).toBe('0.1');
    expect(axisEnd(m.axes[1]!, false)).toBe('2');
    expect(axisEnd(m.axes[2]!, true)).toBe('b');
  });
});
