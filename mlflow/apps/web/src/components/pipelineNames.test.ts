import { describe, expect, it } from 'vitest';
import { humanizeClass, plainStepName } from './pipelineNames';

const t = (key: string) => `[${key.replace('diagram.plain.', '')}]`;

describe('plainStepName', () => {
  it('names the engine internal steps in words, never by id', () => {
    expect(plainStepName({ name: '_auto_impute_in', class: 'AutoImputer' }, t)).toBe('[inputCheck]');
    expect(plainStepName({ name: 'bool_to_int', class: 'BoolToInt' }, t)).toBe('[boolToInt]');
  });

  it('names a step by its class, with or without the private underscore', () => {
    expect(plainStepName({ name: 's1', class: 'SimpleImputer' }, t)).toBe('[SimpleImputer]');
    expect(plainStepName({ name: 's2', class: '_Log1pTransformer' }, t)).toBe('[Log1p]');
    expect(plainStepName({ name: 's3', class: '_TargetEncodingTransformer' }, t)).toBe('[TargetEncoding]');
  });

  it('spaces out a class it does not know', () => {
    expect(plainStepName({ name: 'model', class: 'LogisticRegression' }, t)).toBe('Logistic Regression');
    expect(humanizeClass('_KNNThing')).toBe('KNN Thing');
  });
});
