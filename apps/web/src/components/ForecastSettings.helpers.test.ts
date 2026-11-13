import { describe, expect, it } from 'vitest';
import { likelyDateColumns } from './ForecastSettings.helpers';

describe('likelyDateColumns', () => {
  it('finds datetime columns and date-like text, never the target or plain text', () => {
    const cols = [
      { name: 'month', kind: 'categorical', sample_values: ['2020-01-01', '2020-02-01', null] },
      { name: 'at', kind: 'datetime', sample_values: [] },
      { name: 'city', kind: 'categorical', sample_values: ['north', 'south'] },
      { name: 'code', kind: 'categorical', sample_values: ['12', '13'] },
      { name: 'sales', kind: 'numeric', sample_values: [1, 2] },
      { name: 'when', kind: 'categorical', sample_values: ['2021/03/04'] },
    ];
    expect(likelyDateColumns(cols, 'when')).toEqual(['month', 'at']);
  });
});
