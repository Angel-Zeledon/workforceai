import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import type { AnalysisResult } from '@/api/types';
import {
  KIND_PARAM_FIELDS,
  TABULAR_SOURCE_KINDS,
  analysisInterpretation,
  buildParams,
  fieldsToFix,
  type Translate,
} from './Analyses.helpers';

const translate = i18n.t as unknown as (key: string, opts: Record<string, unknown>) => string;
const t = ((key: string, opts?: Record<string, unknown>) =>
  translate(key, { ...opts, ns: 'workspaces' })) as Translate;
const exists = (key: string) => i18n.exists(`workspaces:${key}`);

function result(over: Partial<AnalysisResult>): AnalysisResult {
  return {
    test_statistic: 1,
    p_value: 0.01,
    effect_size: null,
    effect_size_name: null,
    ci_low: null,
    ci_high: null,
    table: [],
    interpretation: 'Reject H0 at alpha=0.05 (p=0.01).',
    figure: null,
    extra: {},
    ...over,
  };
}

describe('analysis parameters', () => {
  it('accepts every tabular source kind the API has a driver for, not just CSV', () => {
    for (const k of ['csv_upload', 'excel_upload', 'parquet_upload', 'postgres']) {
      expect(TABULAR_SOURCE_KINDS).toContain(k);
    }
    expect(TABULAR_SOURCE_KINDS).not.toContain('http');
  });

  it('asks for the required columns and never sends empty strings', () => {
    const fields = KIND_PARAM_FIELDS.kaplan_meier;
    expect(fieldsToFix(fields, {}).map((f) => f.name)).toEqual(['time_column', 'event_column']);
    const values = { time_column: 'days', event_column: 'died', group_column: '' };
    expect(fieldsToFix(fields, values)).toEqual([]);
    expect(buildParams(fields, values)).toEqual({ time_column: 'days', event_column: 'died' });
  });

  it('keeps multi-column fields as arrays and validates order and horizon', () => {
    expect(
      buildParams(KIND_PARAM_FIELDS.ols, { response: 'y', predictors: ['a', 'b'] }),
    ).toEqual({ response: 'y', predictors: ['a', 'b'] });
    expect(fieldsToFix(KIND_PARAM_FIELDS.ols, { response: 'y', predictors: [] }).map((f) => f.name)).toEqual([
      'predictors',
    ]);
    const arima = KIND_PARAM_FIELDS.arima;
    expect(fieldsToFix(arima, { column: 'x', order: '1,1', horizon: '0' }).map((f) => f.name)).toEqual([
      'order',
      'horizon',
    ]);
    expect(buildParams(arima, { column: 'x', order: '2, 1, 0', horizon: '12' })).toEqual({
      column: 'x',
      order: [2, 1, 0],
      horizon: 12,
    });
  });
});

describe('analysisInterpretation', () => {
  it('renders the code in the interface language, with formatted numbers', async () => {
    const r = result({
      interpretation_code: 'ttest',
      interpretation_params: { verdict: 'reject', alpha: 0.05, p: 0.0123456, diff: -1.23456, d: 0.5 },
    });
    expect(analysisInterpretation(r, t, exists)).toBe(
      'Statistically significant at α = 0.05 (p = 0.0123): the null hypothesis is rejected. Mean difference = -1.235 (Cohen\'s d = 0.5).',
    );
    await i18n.changeLanguage('es');
    const es = analysisInterpretation(r, t, exists);
    expect(es).toContain('Estadísticamente significativo');
    expect(es).toContain('d de Cohen');
    expect(es).not.toMatch(/Reject|Mean difference/);
  });

  it('falls back to the server prose for old results and unknown codes', () => {
    expect(analysisInterpretation(result({}), t, exists)).toBe('Reject H0 at alpha=0.05 (p=0.01).');
    expect(
      analysisInterpretation(result({ interpretation_code: 'brand_new', interpretation_params: {} }), t, exists),
    ).toBe('Reject H0 at alpha=0.05 (p=0.01).');
  });
});
