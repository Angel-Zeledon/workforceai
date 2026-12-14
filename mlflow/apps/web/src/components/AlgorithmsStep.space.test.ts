import { describe, expect, it } from 'vitest';
import type { ModelSelection } from '@/api/types';
import { trainBlocker } from './AlgorithmsStep.helpers';

const sel = (space: unknown): ModelSelection =>
  ({
    mode: 'compare',
    models: [{ id: 'rf', mode: 'auto', params: {}, tuning: { method: 'hpo', space } }],
  }) as unknown as ModelSelection;

describe('trainBlocker with edited search ranges', () => {
  it('blocks training while a range is invalid', () => {
    expect(trainBlocker('classification', sel([{ name: 'a', type: 'int', low: 5, high: 1 }]), 100)).toBe(
      'algorithms.step.reasonSpace',
    );
  });
  it('lets a valid or untouched space through', () => {
    expect(trainBlocker('classification', sel([{ name: 'a', type: 'int', low: 1, high: 5 }]), 100)).toBeNull();
    expect(trainBlocker('classification', sel(undefined), 100)).toBeNull();
  });
});
