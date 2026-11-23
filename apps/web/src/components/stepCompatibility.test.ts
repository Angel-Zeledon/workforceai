import { describe, expect, it } from 'vitest';
import type { StepCard } from '@/api/types';
import {
  acceptedKinds,
  compatibleColumns,
  incompatibleSelection,
  isKindCompatible,
  isStepOffered,
} from './stepCompatibility';

const card = (id: string, applicable: StepCard['applicable_dtypes'], accepted?: StepCard['accepted_dtypes']) => ({
  id,
  applicable_dtypes: applicable,
  accepted_dtypes: accepted,
});

const scaler = card('standard_scaler', ['numeric']);
const encoder = card('one_hot_encoding', ['categorical']);
const tfidf = card('tfidf', ['text']);
const drop = card('drop_columns', ['any']);
const cols = [
  { name: 'age', kind: 'numeric' },
  { name: 'city', kind: 'categorical' },
  { name: 'flag', kind: 'boolean' },
  { name: 'when', kind: 'datetime' },
  { name: 'story', kind: 'text' },
];

describe('stepCompatibility', () => {
  it('numeric steps take numbers and booleans only', () => {
    expect(isKindCompatible(scaler, 'numeric')).toBe(true);
    expect(isKindCompatible(scaler, 'boolean')).toBe(true);
    expect(isKindCompatible(scaler, 'categorical')).toBe(false);
    expect(isKindCompatible(scaler, 'datetime')).toBe(false);
    expect(isKindCompatible(scaler, 'text')).toBe(false);
  });

  it('encoders take categorical, text, boolean and numeric but not dates', () => {
    expect(compatibleColumns(encoder, cols).map((c) => c.name)).toEqual(['age', 'city', 'flag', 'story']);
  });

  it('text steps take text only', () => {
    expect(compatibleColumns(tfidf, cols).map((c) => c.name)).toEqual(['story']);
  });

  it('an any step accepts everything', () => {
    expect(acceptedKinds(drop)).toBeNull();
    expect(compatibleColumns(drop, cols)).toHaveLength(cols.length);
  });

  it('prefers the server accepted_dtypes list', () => {
    const c = card('x', ['numeric'], ['numeric']);
    expect(isKindCompatible(c, 'boolean')).toBe(false);
  });

  it('imputation depends on the strategy', () => {
    const imp = card('imputation', ['numeric', 'categorical']);
    expect(isKindCompatible(imp, 'categorical', { strategy: 'mean' })).toBe(false);
    expect(isKindCompatible(imp, 'categorical', { strategy: 'most_frequent' })).toBe(true);
  });

  it('lists the selected columns a step cannot take', () => {
    expect(incompatibleSelection(scaler, ['age', 'city', 'when', 'ghost'], cols)).toEqual(['city', 'when']);
  });

  it('offers a step only when some column can feed it', () => {
    const numericOnly = [{ name: 'a', kind: 'numeric' }];
    expect(isStepOffered(tfidf, numericOnly)).toBe(false);
    expect(isStepOffered(scaler, numericOnly)).toBe(true);
    expect(isStepOffered(drop, numericOnly)).toBe(true);
    expect(isStepOffered(tfidf, [])).toBe(true);
  });
});
