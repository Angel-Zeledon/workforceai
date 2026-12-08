import { describe, expect, it } from 'vitest';
import { buildSpec } from './labelExtract.helpers';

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
