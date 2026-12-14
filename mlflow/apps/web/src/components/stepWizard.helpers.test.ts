import { describe, expect, it } from 'vitest';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard } from '@/api/types';
import {
  columnSelectionIssue,
  columnsForStep,
  fitParamsToKinds,
  pruneIncompatible,
  withDtypeBlocks,
  paramErrors,
  stepBlockFor,
  stepsWithDraft,
  type WizardContext,
} from './stepWizard.helpers';

function col(name: string, kind: DatasetColumn['kind']): DatasetColumn {
  return {
    name,
    dtype: kind === 'numeric' ? 'float64' : 'object',
    kind,
    missing: 0,
    missing_pct: 0,
    unique: 3,
    cardinality_pct: 0.1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [],
  };
}

function card(id: string, over: Partial<StepCard> = {}): StepCard {
  return {
    id,
    name: id,
    category: 'scaling',
    description: '',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
    ...over,
  };
}

function step(id: string, type: string, columns: string[], over: Partial<PipelineSpecStep> = {}): PipelineSpecStep {
  return { id, type, columns, params: {}, enabled: true, ...over };
}

const COLUMNS = [col('age', 'numeric'), col('city', 'categorical'), col('y', 'numeric'), col('day', 'datetime')];
const TABULAR: WizardContext = { isForecast: false, target: 'y', dateColumn: null };
const FORECAST: WizardContext = { isForecast: true, target: 'y', dateColumn: 'day' };
const CATALOG = new Map<string, StepCard>([
  ['standard_scaler', card('standard_scaler')],
  ['one_hot_encoding', card('one_hot_encoding', { applicable_dtypes: ['categorical'], changes_columns: true })],
  ['drop_columns', card('drop_columns', { applicable_dtypes: ['any'], changes_columns: true })],
  ['rename_columns', card('rename_columns', { applicable_dtypes: ['any'], changes_columns: true })],
]);

describe('columnsForStep', () => {
  it('blocks the target of a tabular pipeline', () => {
    const cols = columnsForStep(COLUMNS, [], 0, CATALOG, TABULAR);
    expect(cols.find((c) => c.name === 'y')?.block).toEqual({ reason: 'target' });
    expect(cols.find((c) => c.name === 'age')?.block).toBeNull();
  });

  it('keeps the forecast target pickable but blocks the date index', () => {
    const cols = columnsForStep(COLUMNS, [], 0, CATALOG, FORECAST);
    const y = cols.find((c) => c.name === 'y')!;
    expect(y.block).toBeNull();
    expect(y.isTarget).toBe(true);
    expect(cols.find((c) => c.name === 'day')?.block).toEqual({ reason: 'dateIndex' });
  });

  it('blocks columns an earlier step consumed, naming that step', () => {
    const steps = [step('s1', 'one_hot_encoding', ['city']), step('s2', 'standard_scaler', ['age'])];
    const cols = columnsForStep(COLUMNS, steps, 2, CATALOG, TABULAR);
    expect(cols.find((c) => c.name === 'city')?.block).toEqual({
      reason: 'consumed',
      byStepId: 's1',
      byStepType: 'one_hot_encoding',
    });
    // An in-place step does not consume its column.
    expect(cols.find((c) => c.name === 'age')?.block).toBeNull();
  });

  it('only looks at steps before the position, and ignores disabled ones', () => {
    const steps = [step('s1', 'drop_columns', ['age'], { enabled: false }), step('s2', 'drop_columns', ['city'])];
    expect(columnsForStep(COLUMNS, steps, 0, CATALOG, TABULAR).every((c) => c.name === 'y' || !c.block)).toBe(true);
    const at2 = columnsForStep(COLUMNS, steps, 2, CATALOG, TABULAR);
    expect(at2.find((c) => c.name === 'age')?.block).toBeNull();
    expect(at2.find((c) => c.name === 'city')?.block?.reason).toBe('consumed');
  });

  it('follows renames', () => {
    const steps = [step('s1', 'rename_columns', ['age'], { params: { mapping: { age: 'years' } } })];
    const cols = columnsForStep(COLUMNS, steps, 1, CATALOG, TABULAR);
    expect(cols.map((c) => c.name)).toContain('years');
    expect(cols.map((c) => c.name)).not.toContain('age');
  });
});

describe('stepBlockFor', () => {
  it('rejects a numeric-only step for a categorical selection, naming the offending kind', () => {
    expect(stepBlockFor(CATALOG.get('standard_scaler')!, new Set(['categorical']), TABULAR, false)).toEqual({
      reason: 'dtype',
      allowed: ['numeric', 'boolean'],
      offending: ['categorical'],
    });
    expect(stepBlockFor(CATALOG.get('standard_scaler')!, new Set(['numeric']), TABULAR, false)).toBeNull();
    expect(stepBlockFor(CATALOG.get('drop_columns')!, new Set(['text', 'numeric']), TABULAR, false)).toBeNull();
  });

  it('blocks a step whose server extra is missing', () => {
    expect(stepBlockFor(card('tfidf', { available: false }), new Set(), TABULAR, false)).toEqual({
      reason: 'unavailable',
    });
  });

  it('applies the time-series scopes', () => {
    const exoOnly = card('imputation', { applicable_dtypes: ['any'], time_series_scopes: ['exogenous'] });
    const none = card('target_encoding', { applicable_dtypes: ['any'], time_series_scopes: [] });
    expect(stepBlockFor(exoOnly, new Set(), FORECAST, true)).toEqual({ reason: 'notForTarget' });
    expect(stepBlockFor(exoOnly, new Set(), FORECAST, false)).toBeNull();
    expect(stepBlockFor(none, new Set(), FORECAST, false)).toEqual({ reason: 'notForTimeSeries' });
  });
});

describe('columnSelectionIssue', () => {
  it('needs a column, and never mixes the forecast target with others', () => {
    const cols = columnsForStep(COLUMNS, [], 0, CATALOG, FORECAST);
    expect(columnSelectionIssue(cols, [])).toBe('none');
    expect(columnSelectionIssue(cols, ['y'])).toBeNull();
    expect(columnSelectionIssue(cols, ['y', 'age'])).toBe('targetMixed');
  });
});

describe('paramErrors', () => {
  const c = card('pca', {
    param_schema: [
      { name: 'n', kind: 'int', default: 2, description: '', choices: null, minimum: 1, maximum: 10, required: true, group: '' },
      { name: 'ratio', kind: 'float', default: null, description: '', choices: null, minimum: 0, maximum: 1, required: false, group: '' },
      { name: 'mode', kind: 'enum', default: 'a', description: '', choices: ['a', 'b'], minimum: null, maximum: null, required: true, group: '' },
    ],
  });

  it('passes the defaults', () => {
    expect(paramErrors(c, {})).toEqual({});
  });

  it('flags range, integer, required and choice problems', () => {
    expect(paramErrors(c, { n: 0 }).n).toEqual({ key: 'min', values: { min: 1 } });
    expect(paramErrors(c, { n: 11 }).n).toEqual({ key: 'max', values: { max: 10 } });
    expect(paramErrors(c, { n: 2.5 }).n).toEqual({ key: 'notInteger' });
    expect(paramErrors(c, { ratio: 'x' }).ratio).toEqual({ key: 'notNumber' });
    expect(paramErrors(c, { mode: 'z' }).mode).toEqual({ key: 'choice' });
    const noDefault = card('x', { param_schema: [{ ...c.param_schema[0]!, default: null }] });
    expect(paramErrors(noDefault, { n: null }).n).toEqual({ key: 'required' });
  });
});

describe('stepsWithDraft', () => {
  const steps = [step('a', 'standard_scaler', ['age'])];
  it('appends a new step and replaces an edited one in place', () => {
    const draft = step('b', 'drop_columns', ['city']);
    expect(stepsWithDraft(steps, draft, null).map((s) => s.id)).toEqual(['a', 'b']);
    const edited = step('a', 'standard_scaler', ['age', 'y']);
    expect(stepsWithDraft(steps, edited, 'a')).toEqual([edited]);
  });
});

describe('dtype gate, column side', () => {
  const IMPUTE = card('imputation', { applicable_dtypes: ['numeric', 'categorical'] });
  const cols = columnsForStep(COLUMNS, [], 0, CATALOG, TABULAR);

  it('blocks the columns the step cannot run on, by the same rule as stepBlockFor', () => {
    const scaler = CATALOG.get('standard_scaler')!;
    const out = withDtypeBlocks(cols, scaler, {});
    const city = out.find((c) => c.name === 'city');
    expect(city?.block).toMatchObject({ reason: 'dtype', kind: 'categorical' });
    expect(out.find((c) => c.name === 'age')?.block).toBeNull();
    expect(stepBlockFor(scaler, new Set(['categorical']), TABULAR, false, {})).toMatchObject({ reason: 'dtype' });
  });

  it('depends on the imputation strategy, and prunes when it narrows', () => {
    const wide = { strategy: 'most_frequent' };
    const narrow = { strategy: 'mean' };
    expect(withDtypeBlocks(cols, IMPUTE, wide).find((c) => c.name === 'city')?.block).toBeNull();
    expect(withDtypeBlocks(cols, IMPUTE, narrow).find((c) => c.name === 'city')?.block?.reason).toBe('dtype');
    expect(pruneIncompatible(IMPUTE, ['age', 'city'], cols, wide)).toEqual(['age', 'city']);
    expect(pruneIncompatible(IMPUTE, ['age', 'city'], cols, narrow)).toEqual(['age']);
    // Without chosen settings the step is not ruled out for categoricals.
    expect(stepBlockFor(IMPUTE, new Set(['categorical']), TABULAR, false)).toBeNull();
    expect(stepBlockFor(IMPUTE, new Set(['categorical']), TABULAR, false, narrow)).toMatchObject({ reason: 'dtype' });
  });

  it('starts imputation on a strategy that fits the selection', () => {
    expect(fitParamsToKinds(IMPUTE, { strategy: 'mean' }, new Set(['categorical']))).toEqual({
      strategy: 'most_frequent',
    });
    expect(fitParamsToKinds(IMPUTE, { strategy: 'mean' }, new Set(['numeric']))).toEqual({ strategy: 'mean' });
  });
});
