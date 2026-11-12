import { describe, expect, it } from 'vitest';
import type { EnsembleOptions } from '@/api/types';
import { buildEnsemblePayload, defaultBlendMethod, softVotingBlocker } from './ensembles.helpers';

const opts = (over: Partial<EnsembleOptions> = {}): EnsembleOptions => ({
  supported: true,
  reason: null,
  task: 'classification',
  min_members: 2,
  max_members: 10,
  blend_methods: [
    { id: 'soft', label: 'Soft voting', description: '' },
    { id: 'hard', label: 'Hard voting', description: '' },
  ],
  meta_learners: [{ id: 'lr', name: 'Logistic Regression' }],
  trials: [
    { id: 'a', eligible: true, reason: null, supports_proba: true },
    { id: 'b', eligible: true, reason: null, supports_proba: false },
    { id: 'c', eligible: true, reason: null, supports_proba: false },
  ],
  ...over,
});
const m = (id: string) => ({ id, name: id.toUpperCase() });

describe('ensembles helpers', () => {
  it('blocks soft voting naming every member without probabilities', () => {
    expect(softVotingBlocker(opts(), [m('a')])).toBeNull();
    expect(softVotingBlocker(opts(), [m('a'), m('b')])).toMatch(/B doesn't provide/);
    expect(softVotingBlocker(opts(), [m('b'), m('c')])).toMatch(/B, C don't provide/);
  });

  it('defaults to soft only when every member allows it; regression averages', () => {
    expect(defaultBlendMethod(opts(), [m('a')])).toBe('soft');
    expect(defaultBlendMethod(opts(), [m('a'), m('b')])).toBe('hard');
    const reg = opts({
      task: 'regression',
      blend_methods: [{ id: 'average', label: 'Averaging', description: '' }],
    });
    expect(defaultBlendMethod(reg, [m('a'), m('b')])).toBe('average');
  });

  it('builds kind-specific payloads', () => {
    expect(
      buildEnsemblePayload('blend', [m('a'), m('b')], {
        method: 'soft',
        metaLearner: 'lr',
      }),
    ).toEqual({ kind: 'blend', trial_ids: ['a', 'b'], method: 'soft' });
    expect(
      buildEnsemblePayload('stack', [m('a'), m('b')], {
        method: 'soft',
        metaLearner: 'rf',
      }),
    ).toEqual({ kind: 'stack', trial_ids: ['a', 'b'], meta_learner: 'rf' });
  });
});
