import { describe, expect, it } from 'vitest';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, StepCard, StepParameterCard, StepRecommendation } from '@/api/types';
import {
  applyOperation,
  applyRecommendations,
  boardRows,
  canMoveColumnOp,
  clearColumns,
  columnSuggestions,
  editColumnStep,
  isAcrossColumns,
  moveColumnOp,
  newAcrossStep,
  operationOptions,
  operationParams,
  opKey,
  removeColumnFromStep,
  replaceOperation,
  replaceStep,
  stepProblems,
  stepsForColumnPreview,
  traceColumn,
} from './columnBoard.helpers';
import type { WizardContext } from './stepWizard.helpers';

function col(name: string, kind: DatasetColumn['kind'], over: Partial<DatasetColumn> = {}): DatasetColumn {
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
    ...over,
  };
}

function param(name: string, over: Partial<StepParameterCard> = {}): StepParameterCard {
  return {
    name,
    kind: 'float',
    default: null,
    description: '',
    choices: null,
    minimum: null,
    maximum: null,
    required: false,
    group: '',
    ...over,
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

const CARDS: StepCard[] = [
  card('imputation', {
    category: 'imputation',
    applicable_dtypes: ['numeric', 'categorical'],
    param_schema: [
      param('strategy', {
        kind: 'enum',
        default: 'mean',
        choices: ['mean', 'median', 'most_frequent', 'constant'],
        required: true,
      }),
      param('fill_value', { kind: 'string' }),
    ],
  }),
  card('standard_scaler', { time_series_scopes: ['exogenous', 'target'] }),
  card('minmax_scaler', { time_series_scopes: ['exogenous', 'target'] }),
  card('log_transform', { time_series_scopes: ['exogenous', 'target'] }),
  card('normalizer'),
  card('winsorization', { category: 'outliers', param_schema: [param('limits', { default: 0.05 })] }),
  card('one_hot_encoding', {
    category: 'encoding',
    applicable_dtypes: ['categorical'],
    accepted_dtypes: ['categorical', 'text', 'boolean', 'numeric'],
    changes_columns: true,
  }),
  card('ordinal_encoding', {
    category: 'encoding',
    applicable_dtypes: ['categorical'],
    accepted_dtypes: ['categorical', 'text', 'boolean', 'numeric'],
  }),
  card('date_extraction', { category: 'datetime', applicable_dtypes: ['datetime'], changes_columns: true }),
  card('tfidf', { category: 'text', applicable_dtypes: ['text'], changes_columns: true }),
  card('sentence_embeddings', {
    category: 'text',
    applicable_dtypes: ['text'],
    changes_columns: true,
    available: false,
  }),
  card('drop_columns', { category: 'structural', applicable_dtypes: ['any'], changes_columns: true }),
  card('rename_columns', {
    category: 'structural',
    applicable_dtypes: ['any'],
    changes_columns: true,
    param_schema: [param('mapping', { kind: 'unknown', default: {}, required: true })],
  }),
  card('pca', {
    category: 'dimensionality',
    changes_columns: true,
    param_schema: [param('n_components', { kind: 'int', default: 2, required: true })],
  }),
  card('brand_new', { category: 'quantum' }),
];
const BY_ID = new Map(CARDS.map((c) => [c.id, c]));

const COLUMNS = [
  col('age', 'numeric'),
  col('fare', 'numeric'),
  col('city', 'categorical'),
  col('when', 'datetime'),
  col('note', 'text'),
  col('blurb', 'text'),
  col('y', 'numeric'),
];
const TABULAR: WizardContext = { isForecast: false, target: 'y', dateColumn: null };
const FORECAST: WizardContext = { isForecast: true, target: 'y', dateColumn: 'when' };

function step(
  id: string,
  type: string,
  columns: string[],
  params: Record<string, unknown> = {},
  enabled = true,
): PipelineSpecStep {
  return { id, type, columns, params, enabled };
}
const brief = (steps: PipelineSpecStep[]) => steps.map((s) => `${s.type}(${s.columns.join(',')})`);
const rowsOf = (steps: PipelineSpecStep[], ctx = TABULAR) => boardRows(COLUMNS, steps, BY_ID, ctx);
const row = (steps: PipelineSpecStep[], name: string, ctx = TABULAR) =>
  rowsOf(steps, ctx).find((r) => r.name === name)!;

let seq = 0;
function apply(
  steps: PipelineSpecStep[],
  columns: string[],
  type: string,
  params: Record<string, unknown> = {},
  ctx = TABULAR,
) {
  return applyOperation(steps, columns, { type, params }, { catalogById: BY_ID, ctx, newId: () => `n${++seq}` });
}

describe('traceColumn / boardRows', () => {
  it('lists the steps that include a column, in order', () => {
    const steps = [
      step('a', 'imputation', ['age', 'fare']),
      step('b', 'one_hot_encoding', ['city']),
      step('c', 'standard_scaler', ['age']),
    ];
    expect(row(steps, 'age').ops.map((o) => [o.step.id, o.index])).toEqual([['a', 0], ['c', 2]]);
    expect(row(steps, 'fare').ops.map((o) => o.step.id)).toEqual(['a']);
    expect(row(steps, 'note').ops).toEqual([]);
  });

  it('follows a renamed column and keeps listing its later steps', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years']),
    ];
    const r = row(steps, 'age');
    expect(r.ops.map((o) => [o.step.id, o.name])).toEqual([['r', 'age'], ['s', 'years']]);
    expect(r.current).toBe('years');
  });

  it('knows which enabled step replaced the column; a disabled one does not count', () => {
    expect(row([step('o', 'one_hot_encoding', ['city'])], 'city').consumedBy?.step.id).toBe('o');
    expect(row([step('o', 'one_hot_encoding', ['city'], {}, false)], 'city').consumedBy).toBeNull();
    expect(row([step('s', 'standard_scaler', ['age'])], 'age').consumedBy).toBeNull();
  });

  it('blocks the target (tabular) and the date index (time series)', () => {
    expect(row([], 'y').block).toBe('target');
    expect(row([], 'age').block).toBeNull();
    expect(row([], 'when', FORECAST).block).toBe('dateIndex');
    expect(row([], 'y', FORECAST).block).toBeNull();
    expect(row([], 'y', FORECAST).isTargetSeries).toBe(true);
  });

  it('traceColumn reports the name at every position', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years']),
    ];
    expect(traceColumn('age', steps, BY_ID).names).toEqual(['age', 'years', 'years']);
  });
});

describe('applyOperation', () => {
  it('creates a step at the end when nothing matches', () => {
    const r = apply([step('a', 'imputation', ['age'], { strategy: 'mean' })], ['age'], 'standard_scaler');
    expect(brief(r.steps)).toEqual(['imputation(age)', 'standard_scaler(age)']);
    expect(r.stepIdByColumn.age).toBe(r.steps[1]!.id);
  });

  it('puts several columns in one new step', () => {
    const r = apply([], ['age', 'fare'], 'standard_scaler');
    expect(brief(r.steps)).toEqual(['standard_scaler(age,fare)']);
  });

  it('joins an existing enabled step with the same type and identical params', () => {
    const steps = [step('a', 'winsorization', ['age'], { limits: 0.05 })];
    const r = apply(steps, ['fare'], 'winsorization', { limits: 0.05 });
    expect(brief(r.steps)).toEqual(['winsorization(age,fare)']);
    expect(r.stepIdByColumn.fare).toBe('a');
    expect(steps[0]!.columns).toEqual(['age']); // input untouched
  });

  it('does not join a step with other params, or a disabled one', () => {
    const other = apply([step('a', 'winsorization', ['age'], { limits: 0.1 })], ['fare'], 'winsorization', { limits: 0.05 });
    expect(other.steps).toHaveLength(2);
    const off = apply([step('a', 'standard_scaler', ['age'], {}, false)], ['fare'], 'standard_scaler');
    expect(off.steps).toHaveLength(2);
  });

  it('does not join an earlier step when a later one already works on the column', () => {
    const steps = [step('a', 'standard_scaler', ['age']), step('l', 'log_transform', ['fare'])];
    const r = apply(steps, ['fare'], 'standard_scaler');
    expect(brief(r.steps)).toEqual(['standard_scaler(age)', 'log_transform(fare)', 'standard_scaler(fare)']);
  });

  it('is a no-op when the column already ends with that exact operation', () => {
    const steps = [step('a', 'standard_scaler', ['age'])];
    const r = apply(steps, ['age'], 'standard_scaler');
    expect(r.steps).toEqual(steps);
    expect(r.stepIdByColumn.age).toBe('a');
  });

  it('inserts before the step that replaces the column', () => {
    const steps = [step('o', 'one_hot_encoding', ['city']), step('s', 'standard_scaler', ['age'])];
    const r = apply(steps, ['city'], 'imputation', { strategy: 'most_frequent' });
    expect(brief(r.steps)).toEqual(['imputation(city)', 'one_hot_encoding(city)', 'standard_scaler(age)']);
  });

  it('a second operation that also replaces the column takes the place of the first', () => {
    const steps = [step('o', 'one_hot_encoding', ['city', 'note'])];
    const r = apply(steps, ['city'], 'drop_columns');
    expect(brief(r.steps)).toEqual(['one_hot_encoding(note)', 'drop_columns(city)']);
  });

  it('never mixes the forecast target with other columns', () => {
    const alone = apply([step('s', 'standard_scaler', ['y'])], ['age'], 'standard_scaler', {}, FORECAST);
    expect(brief(alone.steps)).toEqual(['standard_scaler(y)', 'standard_scaler(age)']);
    const both = apply([], ['age', 'y'], 'standard_scaler', {}, FORECAST);
    expect(brief(both.steps)).toEqual(['standard_scaler(age)', 'standard_scaler(y)']);
  });

  it('text operations take one column each', () => {
    const r = apply([step('t', 'tfidf', ['note'])], ['city'], 'tfidf');
    expect(brief(r.steps)).toEqual(['tfidf(note)', 'tfidf(city)']);
  });

  it('a text operation swapped into a shared step still takes one column per step', () => {
    const steps = [step('o', 'one_hot_encoding', ['note', 'blurb'])];
    const r = apply(steps, ['note', 'blurb'], 'tfidf');
    expect(brief(r.steps)).toEqual(['tfidf(blurb)', 'tfidf(note)']);
    expect(Object.keys(r.stepIdByColumn)).toEqual(['note', 'blurb']);
    expect(r.stepIdByColumn.note).not.toBe(r.stepIdByColumn.blurb);
    expect(Object.keys(stepProblems(r.steps, COLUMNS, BY_ID, TABULAR))).not.toContain(r.stepIdByColumn.note);
  });

  it('swapping into an operation that replaces the column drops what came after on that column', () => {
    const steps = [
      step('e', 'ordinal_encoding', ['city']),
      step('i', 'imputation', ['city', 'age'], { strategy: 'most_frequent' }),
    ];
    const r = apply(steps, ['city'], 'one_hot_encoding');
    expect(brief(r.steps)).toEqual(['one_hot_encoding(city)', 'imputation(age)']);
    expect(stepProblems(r.steps, COLUMNS, BY_ID, TABULAR)).toEqual({});
  });

  it('uses the current name of a renamed column', () => {
    const steps = [step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } })];
    expect(brief(apply(steps, ['age'], 'standard_scaler').steps)).toEqual([
      'rename_columns(age)',
      'standard_scaler(years)',
    ]);
  });

  it('swaps an operation of the same exclusive kind instead of stacking a second one', () => {
    const steps = [step('s', 'standard_scaler', ['age', 'fare']), step('l', 'log_transform', ['age'])];
    const r = apply(steps, ['age'], 'minmax_scaler');
    expect(brief(r.steps)).toEqual(['standard_scaler(fare)', 'minmax_scaler(age)', 'log_transform(age)']);
  });

  it('swapping the fill of several columns at once keeps them in one step', () => {
    const steps = [step('a', 'imputation', ['age', 'fare'], { strategy: 'mean' })];
    const r = apply(steps, ['age', 'fare'], 'imputation', { strategy: 'median' });
    expect(r.steps).toEqual([step('a', 'imputation', ['age', 'fare'], { strategy: 'median' })]);
  });
});

describe('replaceOperation / editColumnStep', () => {
  it('edits in place when the column is alone in the step', () => {
    const r = editColumnStep([step('a', 'winsorization', ['age'], { limits: 0.05 })], 'a', 'age', { limits: 0.2 }, () => 'n');
    expect(r.stepId).toBe('a');
    expect(r.steps).toEqual([step('a', 'winsorization', ['age'], { limits: 0.2 })]);
  });

  it('splits a shared step: the column gets its own step right after', () => {
    const steps = [step('a', 'winsorization', ['age', 'fare'], { limits: 0.05 }), step('b', 'standard_scaler', ['age'])];
    const r = editColumnStep(steps, 'a', 'age', { limits: 0.2 }, () => 'n');
    expect(r.stepId).toBe('n');
    expect(r.steps).toEqual([
      step('a', 'winsorization', ['fare'], { limits: 0.05 }),
      step('n', 'winsorization', ['age'], { limits: 0.2 }),
      step('b', 'standard_scaler', ['age']),
    ]);
  });

  it('changing a step into one that replaces the column drops the later steps of that column', () => {
    const steps = [step('a', 'imputation', ['age', 'fare']), step('s', 'standard_scaler', ['age', 'fare'])];
    const r = replaceOperation(steps, 'a', ['age'], { type: 'drop_columns', params: {} }, () => 'n', BY_ID);
    expect(brief(r.steps)).toEqual(['imputation(fare)', 'drop_columns(age)', 'standard_scaler(fare)']);
    const w = replaceStep(steps, step('a', 'drop_columns', ['age', 'fare']), BY_ID);
    expect(brief(w)).toEqual(['drop_columns(age,fare)']);
  });

  it('a step that is switched off drops nothing from later steps', () => {
    const steps = [step('a', 'imputation', ['age'], {}, false), step('s', 'standard_scaler', ['age'])];
    const r = replaceOperation(steps, 'a', ['age'], { type: 'drop_columns', params: {} }, () => 'n', BY_ID);
    expect(brief(r.steps)).toEqual(['drop_columns(age)', 'standard_scaler(age)']);
  });

  it('keeps a shared step whole when nothing changed', () => {
    const steps = [step('a', 'winsorization', ['age', 'fare'], { limits: 0.05 })];
    const r = editColumnStep(steps, 'a', 'age', { limits: 0.05 }, () => 'n');
    expect(r).toEqual({ steps, stepId: 'a' });
  });

  it('keeps the disabled state of a split step', () => {
    const steps = [step('a', 'winsorization', ['age', 'fare'], { limits: 0.05 }, false)];
    expect(editColumnStep(steps, 'a', 'age', { limits: 0.2 }, () => 'n').steps[1]!.enabled).toBe(false);
  });

  it('replaces the whole step when every column is selected', () => {
    const steps = [step('a', 'standard_scaler', ['age', 'fare'])];
    const r = replaceOperation(steps, 'a', ['fare', 'age'], { type: 'minmax_scaler', params: {} }, () => 'n');
    expect(r.steps).toEqual([step('a', 'minmax_scaler', ['age', 'fare'])]);
  });
});

describe('removing', () => {
  it('drops the column from the step, and the step when it is empty', () => {
    const steps = [step('a', 'standard_scaler', ['age', 'fare'])];
    const once = removeColumnFromStep(steps, 'a', 'age');
    expect(brief(once)).toEqual(['standard_scaler(fare)']);
    expect(removeColumnFromStep(once, 'a', 'fare')).toEqual([]);
  });

  it('removing a rename moves later steps back to the original name', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years']),
    ];
    expect(removeColumnFromStep(steps, 'r', 'age')).toEqual([step('s', 'standard_scaler', ['age'])]);
  });

  it('clears every operation of several columns', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years', 'fare']),
      step('o', 'one_hot_encoding', ['city']),
    ];
    expect(brief(clearColumns(steps, ['age', 'city'], BY_ID))).toEqual(['standard_scaler(fare)']);
  });
});

describe('renaming', () => {
  it('editing the new name follows through to the later steps of that column', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years', 'fare']),
    ];
    const r = editColumnStep(steps, 'r', 'age', { mapping: { age: 'edad' } }, () => 'n');
    expect(brief(r.steps)).toEqual(['rename_columns(age)', 'standard_scaler(edad,fare)']);
  });
});

describe('renaming to a name that is taken', () => {
  const steps = [
    step('r', 'rename_columns', ['fare'], { mapping: { fare: 'age' } }),
    step('i', 'imputation', ['age'], { strategy: 'mean' }),
  ];
  it('is a problem, as it is for the server', () => {
    expect(stepProblems(steps, COLUMNS, BY_ID, TABULAR).r).toEqual({ kind: 'rename', columns: ['age'] });
  });
  it('two columns may not get the same name, but may swap names', () => {
    const two = (mapping: Record<string, string>) =>
      stepProblems([step('r', 'rename_columns', ['age', 'fare'], { mapping })], COLUMNS, BY_ID, TABULAR).r;
    expect(two({ age: 'x', fare: 'x' })).toEqual({ kind: 'rename', columns: ['x'] });
    expect(two({ age: 'fare', fare: 'age' })).toBeUndefined();
  });
  it('a name freed by an earlier step can be used', () => {
    expect(
      stepProblems(
        [step('d', 'drop_columns', ['age']), step('r', 'rename_columns', ['fare'], { mapping: { fare: 'age' } }), step('s', 'standard_scaler', ['age'])],
        COLUMNS,
        BY_ID,
        TABULAR,
      ),
    ).toEqual({});
  });
  it('never leaves the same column twice in a step', () => {
    const shared = [
      step('r', 'rename_columns', ['fare'], { mapping: { fare: 'f' } }),
      step('s', 'standard_scaler', ['age', 'f']),
    ];
    expect(brief(editColumnStep(shared, 'r', 'fare', { mapping: { fare: 'age' } }, () => 'n').steps)[1]).toBe(
      'standard_scaler(age)',
    );
  });
});

describe('replaceStep', () => {
  it('keeps the later steps of a column when the whole step changes its name, or stops renaming', () => {
    const steps = [
      step('r', 'rename_columns', ['age'], { mapping: { age: 'years' } }),
      step('s', 'standard_scaler', ['years']),
    ];
    expect(brief(replaceStep(steps, step('r', 'rename_columns', ['age'], { mapping: { age: 'edad' } })))[1]).toBe(
      'standard_scaler(edad)',
    );
    expect(brief(replaceStep(steps, step('r', 'log_transform', ['age'])))[1]).toBe('standard_scaler(age)');
  });
});

describe('moving', () => {
  const steps = [
    step('a', 'imputation', ['age'], { strategy: 'mean' }),
    step('b', 'standard_scaler', ['fare']),
    step('c', 'standard_scaler', ['age']),
  ];
  it('moves the step past the previous / next step of the same column', () => {
    expect(moveColumnOp(steps, 'age', 'c', -1, BY_ID).map((s) => s.id)).toEqual(['c', 'a', 'b']);
    expect(moveColumnOp(steps, 'age', 'a', 1, BY_ID).map((s) => s.id)).toEqual(['b', 'c', 'a']);
  });
  it('is a no-op at the ends', () => {
    expect(moveColumnOp(steps, 'age', 'a', -1, BY_ID)).toBe(steps);
    expect(moveColumnOp(steps, 'age', 'c', 1, BY_ID)).toBe(steps);
  });
  it('is refused when it would break the order', () => {
    const s = [step('i', 'imputation', ['city'], { strategy: 'most_frequent' }), step('o', 'one_hot_encoding', ['city'])];
    expect(canMoveColumnOp(s, 'city', 'i', 1, COLUMNS, BY_ID, TABULAR)).toBe(false);
    expect(canMoveColumnOp(s, 'city', 'i', -1, COLUMNS, BY_ID, TABULAR)).toBe(false);
    expect(canMoveColumnOp(steps, 'age', 'c', -1, COLUMNS, BY_ID, TABULAR)).toBe(true);
  });
});

describe('operationOptions', () => {
  const opts = (names: string[], steps: PipelineSpecStep[] = [], ctx = TABULAR) =>
    operationOptions(
      rowsOf(steps, ctx).filter((r) => names.includes(r.name)),
      CARDS,
      BY_ID,
      ctx,
    );
  const keys = (names: string[], steps?: PipelineSpecStep[], ctx = TABULAR) => opts(names, steps, ctx).map((o) => o.key);

  it('offers only what is valid for the type, imputation as plain variants', () => {
    const city = keys(['city']);
    expect(city).toContain('imputation:most_frequent');
    expect(city).toContain('imputation:constant');
    expect(city).not.toContain('imputation:mean');
    expect(city).not.toContain('standard_scaler');
    expect(city).toContain('one_hot_encoding');
    const age = keys(['age']);
    expect(age).toContain('imputation:median');
    expect(age).toContain('standard_scaler');
    expect(age).not.toContain('tfidf');
  });

  it('leaves out across-column operations and steps not installed on the server', () => {
    expect(keys(['age'])).not.toContain('pca');
    expect(keys(['age'])).not.toContain('normalizer');
    expect(keys(['note'])).not.toContain('sentence_embeddings');
  });

  it('marks what works but is not meant for the type as unusual', () => {
    const age = opts(['age']);
    expect(age.find((o) => o.key === 'ordinal_encoding')?.usual).toBe(false);
    expect(age.find((o) => o.key === 'standard_scaler')?.usual).toBe(true);
  });

  it('groups by plain purpose; an unknown category still shows', () => {
    const age = opts(['age']);
    const group = (k: string) => age.find((o) => o.key === k)?.group;
    expect(group('imputation:mean')).toBe('fill');
    expect(group('standard_scaler')).toBe('scale');
    expect(group('log_transform')).toBe('distribution');
    expect(group('winsorization')).toBe('outliers');
    expect(group('drop_columns')).toBe('remove');
    expect(group('brand_new')).toBe('other');
  });

  it('says what is already applied and what would be replaced', () => {
    const steps = [step('s', 'standard_scaler', ['age'])];
    const age = opts(['age'], steps);
    expect(age.find((o) => o.key === 'standard_scaler')?.applied).toBe(true);
    const minmax = age.find((o) => o.key === 'minmax_scaler')!;
    expect(minmax.applied).toBe(false);
    expect(minmax.replaces?.step.id).toBe('s');
    expect(age.find((o) => o.key === 'log_transform')?.replaces).toBeNull();
  });

  it('for several columns, says how many an operation fits', () => {
    const o = opts(['age', 'city']);
    expect(o.find((x) => x.key === 'standard_scaler')?.columns).toEqual(['age']);
    expect(o.find((x) => x.key === 'imputation:most_frequent')?.columns).toEqual(['age', 'city']);
    expect(o.find((x) => x.key === 'rename_columns')).toBeUndefined();
  });

  it('a replaced column still offers what can run before, but not a rename', () => {
    const steps = [step('o', 'one_hot_encoding', ['city'])];
    const city = keys(['city'], steps);
    expect(city).toContain('imputation:most_frequent');
    expect(city).not.toContain('rename_columns');
  });

  it('blocked columns get nothing; time series honours the scopes', () => {
    expect(keys(['y'])).toEqual([]);
    expect(keys(['y'], [], FORECAST)).toEqual(['standard_scaler', 'minmax_scaler', 'log_transform']);
  });

  it('seeds defaults, and the rename with the current name', () => {
    expect(operationParams(BY_ID.get('winsorization')!, {}, 'age')).toEqual({ limits: 0.05 });
    expect(operationParams(BY_ID.get('imputation')!, { strategy: 'median' }, 'age')).toEqual({ strategy: 'median' });
    expect(operationParams(BY_ID.get('rename_columns')!, {}, 'age')).toEqual({ mapping: { age: 'age' } });
  });

  it('opKey names a variant by its strategy', () => {
    expect(opKey({ type: 'imputation', params: { strategy: 'median' } })).toBe('imputation:median');
    expect(opKey({ type: 'imputation', params: {} })).toBe('imputation:mean');
    expect(opKey({ type: 'standard_scaler', params: {} })).toBe('standard_scaler');
  });
});

describe('across columns', () => {
  it('recognises them by category, and the row normaliser', () => {
    expect(isAcrossColumns(BY_ID.get('pca')!)).toBe(true);
    expect(isAcrossColumns(BY_ID.get('normalizer')!)).toBe(true);
    expect(isAcrossColumns(BY_ID.get('standard_scaler')!)).toBe(false);
  });
  it('starts with every column it can use that is still there', () => {
    const s = newAcrossStep(BY_ID.get('pca')!, [step('d', 'drop_columns', ['fare'])], COLUMNS, BY_ID, TABULAR, 'n');
    expect(s).toEqual(step('n', 'pca', ['age'], { n_components: 2 }));
  });
});

describe('stepProblems', () => {
  const problems = (steps: PipelineSpecStep[], ctx = TABULAR) => stepProblems(steps, COLUMNS, BY_ID, ctx);
  it('is empty for a sound pipeline', () => {
    expect(problems([step('a', 'standard_scaler', ['age']), step('o', 'one_hot_encoding', ['city'])])).toEqual({});
  });
  it('flags a column replaced earlier, a missing one, the target, a wrong type and no columns', () => {
    const p = problems([
      step('o', 'one_hot_encoding', ['city']),
      step('i', 'imputation', ['city'], { strategy: 'most_frequent' }),
      step('m', 'standard_scaler', ['ghost']),
      step('t', 'standard_scaler', ['y']),
      step('d', 'standard_scaler', ['note']),
      step('e', 'standard_scaler', []),
      step('x', 'tfidf', ['note', 'when']),
    ]);
    expect(p.o).toBeUndefined();
    expect(p.i).toEqual({ kind: 'consumed', columns: ['city'], byIndex: 0 });
    expect(p.m).toEqual({ kind: 'missing', columns: ['ghost'] });
    expect(p.t).toEqual({ kind: 'target', columns: ['y'] });
    expect(p.d).toEqual({ kind: 'dtype', columns: ['note'] });
    expect(p.e).toEqual({ kind: 'empty', columns: [] });
    expect(p.x).toMatchObject({ kind: 'single' });
  });
  it('flags a PCA that keeps more components than it has columns', () => {
    const p = problems([step('p', 'pca', ['age'], { n_components: 2 })]).p;
    expect(p).toEqual({ kind: 'components', columns: ['age'] });
    expect(problems([step('p', 'pca', ['age', 'fare'], { n_components: 2 })])).toEqual({});
    const left = removeColumnFromStep([step('p', 'pca', ['age', 'fare'], { n_components: 2 })], 'p', 'fare');
    expect(problems(left).p).toMatchObject({ kind: 'components' });
  });
  it('flags settings the step cannot run with', () => {
    expect(problems([step('p', 'pca', ['age'], { n_components: null })]).p).toEqual({ kind: 'params', columns: [] });
  });
  it('ignores disabled steps', () => {
    expect(problems([step('e', 'standard_scaler', [], {}, false)])).toEqual({});
  });
});

describe('recommendations', () => {
  const rec = (rule: string, s: PipelineSpecStep): StepRecommendation => ({ rule, step: s, reasoning: rule });
  const RECS = [
    rec('drop', step('r1', 'drop_columns', ['fare'])),
    rec('fill', step('r2', 'imputation', ['age', 'fare'], { strategy: 'median' })),
    rec('onehot', step('r3', 'one_hot_encoding', ['city'])),
    rec('pca', step('r4', 'pca', ['age', 'fare'], { n_components: 2 })),
  ];

  it('are suggested per column until that column has that kind of operation', () => {
    const names = (steps: PipelineSpecStep[], c: string) =>
      columnSuggestions(row(steps, c), RECS, BY_ID, TABULAR).map((r) => r.rule);
    expect(names([], 'age')).toEqual(['fill']);
    expect(names([], 'city')).toEqual(['onehot']);
    // A column the engine says to remove needs nothing else.
    expect(names([], 'fare')).toEqual(['drop']);
    // The user chose another fill: do not nag.
    expect(names([step('x', 'imputation', ['age'], { strategy: 'mean' })], 'age')).toEqual([]);
    expect(names([step('x', 'one_hot_encoding', ['city'])], 'city')).toEqual([]);
  });

  it('apply to all in order, skipping columns that are handled or gone, and across-column ones', () => {
    const r = applyRecommendations([], RECS, COLUMNS, { catalogById: BY_ID, ctx: TABULAR, newId: () => 'n' });
    expect(brief(r.steps)).toEqual(['drop_columns(fare)', 'imputation(age)', 'one_hot_encoding(city)']);
    expect(r.columns).toEqual(['fare', 'age', 'city']);
    // Ids come from the recommendation, so it reads as added.
    expect(r.steps.map((s) => s.id)).toEqual(['r1', 'r2', 'r3']);
  });
});

describe('stepsForColumnPreview', () => {
  it('narrows the step to one column and keeps the rest of the pipeline', () => {
    const steps = [step('i', 'imputation', ['age']), step('a', 'standard_scaler', ['age', 'fare'])];
    expect(brief(stepsForColumnPreview(steps, 'a', 'fare', {}))).toEqual(['imputation(age)', 'standard_scaler(fare)']);
  });
  it('previews a disabled step as if it ran, with the draft settings', () => {
    const steps = [step('a', 'winsorization', ['age', 'fare'], { limits: 0.05 }, false)];
    expect(stepsForColumnPreview(steps, 'a', 'fare', { limits: 0.3 })).toEqual([
      step('a', 'winsorization', ['fare'], { limits: 0.3 }),
    ]);
  });
});
