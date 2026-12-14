import { describe, expect, it } from 'vitest';
import {
  addStep,
  duplicateStep,
  moveStep,
  removeStep,
  seedParamsFromCatalog,
  toggleEnabled,
  updateStepColumns,
  updateStepParams,
} from './PipelineStudio.helpers';
import type { PipelineSpecStep, StepCard } from '@/api/types';

const scalerCard: StepCard = {
  id: 'standard_scaler',
  name: 'Standard scaler',
  category: 'scaling',
  description: 'Z-score scale numeric columns.',
  applicable_dtypes: ['numeric'],
  param_schema: [
    {
      name: 'with_mean',
      kind: 'bool',
      default: true,
      description: '',
      choices: null,
      minimum: null,
      maximum: null,
      required: false,
      group: 'General',
    },
    {
      name: 'unset_default',
      kind: 'string',
      default: null,
      description: '',
      choices: null,
      minimum: null,
      maximum: null,
      required: false,
      group: 'General',
    },
  ],
  changes_columns: false,
};

const mkStep = (over: Partial<PipelineSpecStep> = {}): PipelineSpecStep => ({
  id: 's1',
  type: 'standard_scaler',
  columns: [],
  params: {},
  enabled: true,
  ...over,
});

describe('seedParamsFromCatalog', () => {
  it('seeds only params with a non-null default', () => {
    expect(seedParamsFromCatalog(scalerCard)).toEqual({ with_mean: true });
  });
});

describe('addStep', () => {
  it('appends a new step seeded from the catalog card, returning its id', () => {
    const { steps, newStepId } = addStep([], scalerCard);
    expect(steps).toHaveLength(1);
    expect(steps[0].type).toBe('standard_scaler');
    expect(steps[0].params).toEqual({ with_mean: true });
    expect(steps[0].enabled).toBe(true);
    expect(steps[0].id).toBe(newStepId);
  });

  it('inserts at a given index instead of the end', () => {
    const base = [mkStep({ id: 'a' }), mkStep({ id: 'b' })];
    const { steps } = addStep(base, scalerCard, 1);
    expect(steps.map((s) => s.id)).toEqual(['a', steps[1].id, 'b']);
  });

  it('generates distinct ids for successive calls', () => {
    const { newStepId: id1 } = addStep([], scalerCard);
    const { newStepId: id2 } = addStep([], scalerCard);
    expect(id1).not.toBe(id2);
  });
});

describe('removeStep', () => {
  it('drops the step with the given id and leaves the rest untouched', () => {
    const base = [mkStep({ id: 'a' }), mkStep({ id: 'b' })];
    expect(removeStep(base, 'a').map((s) => s.id)).toEqual(['b']);
  });
});

describe('duplicateStep', () => {
  it('clones the step directly after the original with a new id', () => {
    const base = [mkStep({ id: 'a', columns: ['x'], params: { k: 1 } })];
    const { steps, newStepId } = duplicateStep(base, 'a');
    expect(steps.map((s) => s.id)).toEqual(['a', newStepId]);
    expect(steps[1].columns).toEqual(['x']);
    expect(steps[1].params).toEqual({ k: 1 });
    // Independent copies, not shared references.
    expect(steps[1].columns).not.toBe(steps[0].columns);
  });

  it('is a no-op (returns null id) when the step id is not found', () => {
    const base = [mkStep({ id: 'a' })];
    const { steps, newStepId } = duplicateStep(base, 'missing');
    expect(steps).toBe(base);
    expect(newStepId).toBeNull();
  });
});

describe('toggleEnabled', () => {
  it('flips enabled on the matching step only', () => {
    const base = [mkStep({ id: 'a', enabled: true }), mkStep({ id: 'b', enabled: true })];
    const next = toggleEnabled(base, 'a');
    expect(next.find((s) => s.id === 'a')?.enabled).toBe(false);
    expect(next.find((s) => s.id === 'b')?.enabled).toBe(true);
  });
});

describe('moveStep', () => {
  it('moves a step from one index to another', () => {
    const base = [mkStep({ id: 'a' }), mkStep({ id: 'b' }), mkStep({ id: 'c' })];
    expect(moveStep(base, 0, 2).map((s) => s.id)).toEqual(['b', 'c', 'a']);
    expect(moveStep(base, 2, 0).map((s) => s.id)).toEqual(['c', 'a', 'b']);
  });

  it('is a no-op when indices are equal or out of range', () => {
    const base = [mkStep({ id: 'a' }), mkStep({ id: 'b' })];
    expect(moveStep(base, 0, 0)).toBe(base);
    expect(moveStep(base, -1, 1)).toBe(base);
    expect(moveStep(base, 0, 5)).toBe(base);
  });
});

describe('updateStepParams / updateStepColumns', () => {
  it('replaces params/columns only on the matching step', () => {
    const base = [mkStep({ id: 'a' }), mkStep({ id: 'b' })];
    const withParams = updateStepParams(base, 'a', { k: 2 });
    expect(withParams.find((s) => s.id === 'a')?.params).toEqual({ k: 2 });
    expect(withParams.find((s) => s.id === 'b')?.params).toEqual({});

    const withCols = updateStepColumns(base, 'b', ['age']);
    expect(withCols.find((s) => s.id === 'b')?.columns).toEqual(['age']);
    expect(withCols.find((s) => s.id === 'a')?.columns).toEqual([]);
  });
});
