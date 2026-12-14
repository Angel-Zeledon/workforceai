import { describe, expect, it } from 'vitest';
import {
  agreementChoices,
  bandSummary,
  buildSpec,
  extraTokens,
  suggestedBudget,
} from './labelExtract.helpers';

const base = {
  mode: 'classify' as const,
  column: 'review',
  labelsText: 'positive\n negative \n\n',
  examplesText: 'great => positive\nbroken line\nawful => negative',
  fields: [],
  instruction: '  hotel reviews ',
  maskPii: true,
  truth: 'sentiment',
};

describe('buildSpec', () => {
  it('builds a classify spec from the form text', () => {
    const spec = buildSpec(base);
    expect(spec.labels).toEqual(['positive', 'negative']);
    expect(spec.examples).toEqual([
      { text: 'great', label: 'positive' },
      { text: 'awful', label: 'negative' },
    ]);
    expect(spec.true_label_column).toBe('sentiment');
    expect(spec.instruction).toBe('hotel reviews');
    expect(spec.fields).toBeUndefined();
  });

  it('builds an extract spec and drops blank fields', () => {
    const spec = buildSpec({
      ...base,
      mode: 'extract',
      fields: [
        { key: 1, name: 'kind', type: 'enum', optionsText: 'bug, praise ,', description: '' },
        { key: 2, name: '  ', type: 'text', optionsText: '' },
        { key: 3, name: 'amount', type: 'number', optionsText: 'ignored', description: 'in euros' },
      ],
    });
    expect(spec.fields).toEqual([
      { name: 'kind', type: 'enum', options: ['bug', 'praise'] },
      { name: 'amount', type: 'number', description: 'in euros' },
    ]);
    expect(spec.labels).toBeUndefined();
    expect(spec.true_label_column).toBeUndefined();
  });
});

describe('evidence-based confidence helpers', () => {
  it('offers none, a share, all and the server default once, sorted', () => {
    expect(agreementChoices(0.2)).toEqual([0, 0.2, 0.5, 1]);
    expect(agreementChoices(0.35)).toEqual([0, 0.2, 0.35, 0.5, 1]);
  });

  it('prices the second reading as a share of a full pass', () => {
    expect(extraTokens(10000, 0)).toBe(0);
    expect(extraTokens(10000, 0.2)).toBe(2000);
    expect(extraTokens(10000, 5)).toBe(10000);
    expect(suggestedBudget(10000, 10000, 1)).toBe(24000);
    expect(suggestedBudget(10, 10, 0)).toBe(5000);
  });

  it('summarises a band only when rows were reviewed', () => {
    expect(bandSummary({ rows: 100, reviewed: 0, correct: 0, accuracy: null, low: null, high: null })).toBeNull();
    expect(bandSummary({ rows: 100, reviewed: 50, correct: 47, accuracy: 0.94, low: 0.84, high: 0.98 })).toEqual({
      pct: '94%',
      reviewed: 50,
      correct: 47,
      low: '84%',
      high: '98%',
    });
  });
});
