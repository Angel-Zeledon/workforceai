import { describe, expect, it } from 'vitest';
import type { PipelineDiff } from '@/api/types';
import {
  changeCount,
  defaultPair,
  showDelta,
  showMetric,
  showValue,
  versionOption,
} from './PipelineVersionDiff.helpers';

describe('version comparison helpers', () => {
  it('writes values on one line', () => {
    expect(showValue(null)).toBe('—');
    expect(showValue('')).toBe('""');
    expect(showValue('mean')).toBe('mean');
    expect(showValue(3)).toBe('3');
    expect(showValue({ a: [1] })).toBe('{"a":[1]}');
  });

  it('writes metrics without float noise and deltas with a sign', () => {
    expect(showMetric(0.7400000001)).toBe('0.74');
    expect(showDelta(0.74 - 0.71)).toBe('+0.03');
    expect(showDelta(-0.0125)).toBe('-0.0125');
    expect(showDelta(0)).toBe('0');
    expect(showDelta(0.00001)).toBe('0');
  });

  it('shows the message next to the version, cut when long', () => {
    expect(versionOption('v3', null)).toBe('v3');
    expect(versionOption('v3', '  ')).toBe('v3');
    expect(versionOption('v3', 'scaled income')).toBe('v3 · scaled income');
    expect(versionOption('v3', 'x'.repeat(60))).toHaveLength('v3 · '.length + 40);
  });

  it('compares the selected version with the previous one by default', () => {
    const v = [
      { id: 'c', version: 3 },
      { id: 'a', version: 1 },
      { id: 'b', version: 2 },
    ];
    expect(defaultPair(v, 'c')).toEqual({ from: 'b', to: 'c' });
    expect(defaultPair(v, 'a')).toEqual({ from: 'a', to: 'b' });
    expect(defaultPair(v, 'zz')).toBeNull();
    expect(defaultPair([{ id: 'a', version: 1 }], 'a')).toBeNull();
  });

  it('counts the listed changes', () => {
    const none = { added: 0, removed: 0, changed: 0 };
    const steps = { added: [], removed: [], changed: [], reordered: false, counts: none };
    const diff = {
      identical: true,
      steps,
      recipes: { added: [], removed: [], changed: [], counts: none },
      models: { added: [], removed: [], changed: [], counts: none, options: [] },
      validation: [],
      forecast: [],
      dataset: null,
      target: null,
      name: null,
      truncated: false,
    } as PipelineDiff;
    expect(changeCount(diff)).toBe(0);
    expect(
      changeCount({
        ...diff,
        steps: { ...steps, reordered: true, counts: { ...none, added: 2 } },
        name: { from: 'a', to: 'b' },
      }),
    ).toBe(4);
  });
});
