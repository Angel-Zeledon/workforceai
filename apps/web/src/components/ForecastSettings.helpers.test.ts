import { describe, expect, it } from 'vitest';
import { defaultGapFill, likelyDateColumns, resolveForecast } from './ForecastSettings.helpers';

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

describe('defaultGapFill', () => {
  it('counts a missing day of sales as zero and estimates stock or prices', () => {
    expect(defaultGapFill('ventas')).toBe('zero');
    expect(defaultGapFill('Unidades_Vendidas')).toBe('zero');
    expect(defaultGapFill('units sold')).toBe('zero');
    expect(defaultGapFill('facturación')).toBe('zero');
    expect(defaultGapFill('stock_units')).toBe('interpolate');
    expect(defaultGapFill('precio')).toBe('interpolate');
    expect(defaultGapFill('y')).toBe('interpolate');
    expect(defaultGapFill(null)).toBe('interpolate');
  });
});

describe('resolveForecast', () => {
  it('keeps the series column, gap rule and calendar', () => {
    const f = resolveForecast({ series_column: 'sku', gap_fill: 'zero', calendar: { country: 'CO', events: false } });
    expect(f).toMatchObject({ fh: 12, series_column: 'sku', gap_fill: 'zero', calendar: { country: 'CO', events: false } });
    expect(resolveForecast(undefined)).not.toHaveProperty('series_column');
  });
});
