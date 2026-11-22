/**
 * No-raw-literal coverage for the Algorithms step of the Pipeline Studio
 * (algorithm list and cards, per-parameter fields and their "?" help, the
 * tuning row, forecast settings) and the setup-params DynamicForm.
 *
 * Parameter names, descriptions, effect notes, model names and families
 * come from the engine (`describe_*`) and stay untranslated, so they are
 * passed in `allow`. `None` is Python's literal, shown as code.
 */
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ModelCard,
  ModelParameterCard,
  ModelSelection,
  SetupParam,
  SetupParamSchema,
  TaskType,
} from '@/api/types';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { AlgorithmsStep } from './AlgorithmsStep';
import { DynamicForm } from './DynamicForm';
import { ForecastSettings } from './ForecastSettings';
import { ParameterField } from './ParameterField';

const modelMock = vi.fn();
vi.mock('@/api/endpoints', () => ({
  describeApi: { model: (task: string, id: string) => modelMock(task, id) },
}));
// The stepper's strings belong to the experiment pages and are covered there.
vi.mock('./Stepper', () => ({ Stepper: () => null }));

function card(id: string, name: string, family: string, task: TaskType, hyper: ModelParameterCard[] = []): ModelCard {
  return {
    id,
    name,
    task,
    description: '',
    library: 'sklearn',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: hyper,
    tags: [],
    family,
    tuning_limits: {
      max_grid_combinations: 500,
      grid_fallback_iter: 200,
      n_iter: { default: 10, min: 1, max: 200 },
      folds: { default: 5, min: 2, max: 10 },
      n_trials: { default: 20, min: 1, max: 200 },
      timeout_s: { default: 600, min: 10, max: 3600 },
    },
  };
}

function p(over: Partial<ModelParameterCard> & { name: string }): ModelParameterCard {
  return {
    kind: 'unknown',
    default: null,
    description: `${over.name} description`,
    choices: null,
    minimum: null,
    maximum: null,
    required: false,
    group: 'Search space',
    long_description: '',
    valid_range: null,
    effect: null,
    ...over,
  };
}

const RF_PARAMS = [
  p({
    name: 'n_estimators',
    kind: 'int',
    default: 100,
    minimum: 10,
    maximum: 300,
    valid_range: 'integer ≥ 1',
    effect: { kind: 'numeric', increase: 'Uses more trees.', decrease: 'Uses fewer trees.', condition: 'bootstrap is on' },
  }),
  p({ name: 'criterion', kind: 'enum', default: 'gini', choices: ['gini', 'entropy'] }),
  p({ name: 'bootstrap', kind: 'bool', default: true }),
  p({ name: 'min_impurity', kind: 'float', default: 0 }),
  p({ name: 'max_features', kind: 'unknown', default: 'sqrt', choices: ['sqrt', null] }),
  p({ name: 'max_depth', kind: 'int', default: null, minimum: 1, maximum: 11 }),
  p({ name: 'class_weight', kind: 'enum', default: null, choices: [null, 'balanced'], group: 'Other parameters' }),
];

/** Engine data rendered verbatim. */
const API_DATA = [
  'Random Forest',
  'Logistic Regression',
  'Naive Forecaster',
  'Trees & ensembles',
  'Linear models',
  'Baselines',
  ...RF_PARAMS.map((x) => x.name),
  ...RF_PARAMS.map((x) => x.description),
  'gini',
  'entropy',
  'balanced',
  'sqrt',
  'None',
];

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

function renderStep(task: TaskType, selection: ModelSelection, extra: Record<string, unknown> = {}) {
  const models =
    task === 'time_series'
      ? [card('naive', 'Naive Forecaster', 'Baselines', task)]
      : [
          card('rf', 'Random Forest', 'Trees & ensembles', task),
          card('lr', 'Logistic Regression', 'Linear models', task),
          card('x', 'Logistic Regression', '', task),
        ];
  return renderPseudo(
    <AlgorithmsStep
      task={task}
      models={models}
      modelSelection={selection}
      onTrain={vi.fn()}
      onCancel={vi.fn()}
      {...extra}
    />,
    { wrapper },
  );
}

async function hoverTip(name: string) {
  await userEvent.hover(screen.getByRole('button', { name: pseudo(name) }));
  return screen.findByRole('tooltip');
}

beforeEach(() => {
  modelMock.mockReset();
  modelMock.mockImplementation((task: TaskType, id: string) =>
    Promise.resolve(card(id, 'Random Forest', 'Trees & ensembles', task, RF_PARAMS)),
  );
});

describe('no raw literals', () => {
  it('algorithms step: list, empty search and automatic card', async () => {
    renderStep('classification', { mode: 'compare', include: ['rf'] });
    expect(screen.getByText(pseudo('1 algorithm selected'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: API_DATA });
    await userEvent.type(screen.getByLabelText(pseudo('Search algorithms')), 'zzz');
    expect(screen.getByText(pseudo('No algorithms match.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: API_DATA });
  });

  it('algorithms step: manual card with advanced parameters, help tooltip and tuning', async () => {
    renderStep('classification', { mode: 'compare', models: [{ id: 'rf', mode: 'manual', params: { min_impurity: 0.5 } }] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await within(rf).findByRole('slider', { name: 'n_estimators' });
    await userEvent.click(within(rf).getByRole('button', { name: pseudo('Advanced parameters (1)') }));
    await userEvent.click(within(rf).getByRole('radio', { name: pseudo('Random search') }));
    expect(within(rf).getByText(pseudo('Iterations'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: API_DATA });

    const tip = await hoverTip('About n_estimators');
    expect(tip).toHaveTextContent(pseudo('What it is'));
    expectNoRawLiterals(document.body, { allow: [...API_DATA, 'Uses more trees.', 'Uses fewer trees.'] });
    await userEvent.unhover(screen.getByRole('button', { name: pseudo('About n_estimators') }));

    await hoverTip('About tuning Random Forest');
    expectNoRawLiterals(document.body, { allow: API_DATA });
  });

  it('algorithms step: Bayesian trials and timeout help', async () => {
    modelMock.mockImplementation((task: TaskType, id: string) =>
      Promise.resolve({ ...card(id, 'Random Forest', 'Trees & ensembles', task, RF_PARAMS), tuning_methods: ['random', 'grid', 'optuna'] }),
    );
    renderStep('classification', { mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    const bayes = within(rf).getByRole('radio', { name: pseudo('Bayesian') });
    await vi.waitFor(() => expect(bayes).not.toHaveAttribute('aria-disabled', 'true'));
    await userEvent.click(bayes);
    await hoverTip('About trials');
    expectNoRawLiterals(document.body, { allow: API_DATA });
    await userEvent.unhover(screen.getByRole('button', { name: pseudo('About trials') }));
    await hoverTip('About the tuning timeout');
    expectNoRawLiterals(document.body, { allow: API_DATA });
  });

  it('algorithms step: tuning disabled for a parameterless algorithm', async () => {
    modelMock.mockImplementation((task: TaskType, id: string) => Promise.resolve(card(id, 'Random Forest', 'Trees & ensembles', task)));
    renderStep('classification', { mode: 'compare', include: ['rf'] });
    expect(await screen.findByText(pseudo('This algorithm has no search space to tune.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: API_DATA });
  });

  it('time series: forecast settings, warnings and every "?" tooltip', async () => {
    renderStep(
      'time_series',
      { mode: 'compare', models: [{ id: 'naive', mode: 'auto', params: {} }] },
      { datasetRows: 30, dateColumns: ['month', 'promo', 'sales'], dateCandidates: ['month', 'promo'] },
    );
    expect(screen.getByText(pseudo('Forecast settings'))).toBeInTheDocument();
    expect(await screen.findByText(pseudo('Tuning is available for classification and regression.'))).toBeInTheDocument();
    const allow = [...API_DATA, 'month', 'promo', 'sales'];
    expectNoRawLiterals(document.body, { allow });
    for (const label of [
      'About the date column',
      'About the forecast horizon',
      'About cross-validation folds',
      'About the fold strategy',
    ]) {
      await hoverTip(label);
      expectNoRawLiterals(document.body, { allow });
      await userEvent.unhover(screen.getByRole('button', { name: pseudo(label) }));
    }
  });

  it('forecast settings without a date-like column', () => {
    renderPseudo(<ForecastSettings value={undefined} onChange={vi.fn()} rows={500} dateColumns={['promo']} />);
    expect(screen.getByText(pseudo('No date column: rows are treated as already in time order.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['promo'] });
  });

  it('parameter field: choice, toggle and note help, reset button and suggestions', async () => {
    const onChange = vi.fn();
    const fields: ModelParameterCard[] = [
      p({ name: 'criterion', kind: 'enum', default: 'gini', choices: ['gini', 'entropy'], effect: { kind: 'choice', options: { gini: 'Mixed classes.' } } }),
      p({ name: 'bootstrap', kind: 'bool', default: true, effect: { kind: 'toggle', on: 'Resamples rows.', off: 'Uses all rows.' } }),
      p({ name: 'random_state', kind: 'unknown', default: null, choices: [null, 42], effect: { kind: 'note', text: 'Fix it.' } }),
    ];
    const allow = [...fields.map((f) => f.name), ...fields.map((f) => f.description), 'gini', 'entropy', 'None', 'Mixed classes.',
      // `<code>gini</code>: Mixed classes.`: the option meaning from the engine after its code value.
      ': Mixed classes.', 'Resamples rows.', 'Uses all rows.', 'Fix it.'];
    for (const f of fields) {
      const { unmount } = renderPseudo(<ParameterField param={f} value={true} hasValue onChange={onChange} />);
      expect(screen.getByRole('button', { name: pseudo(`Reset ${f.name}`) })).toBeInTheDocument();
      await hoverTip(`About ${f.name}`);
      expectNoRawLiterals(document.body, { allow });
      unmount();
    }
  });

  it('dynamic setup form', () => {
    const mk = (x: Partial<SetupParam> & Pick<SetupParam, 'name' | 'kind'>): SetupParam => ({
      default: null,
      description: '',
      choices: null,
      minimum: null,
      maximum: null,
      required: false,
      group: 'General',
      ...x,
    });
    const schema: SetupParamSchema = {
      task: 'classification',
      groups: ['General', 'Preprocessing'],
      parameters: [
        mk({ name: 'fold', kind: 'int', minimum: 2, maximum: 20, required: true, description: 'Number of folds.' }),
        mk({ name: 'fold_strategy', kind: 'enum', choices: ['kfold', 'stratifiedkfold'] }),
        mk({ name: 'index', kind: 'column' }),
        mk({ name: 'session_id', kind: 'string' }),
        mk({ name: 'normalize', kind: 'bool', group: 'Preprocessing', description: 'Scale features.' }),
      ],
    } as SetupParamSchema;
    renderPseudo(<DynamicForm schema={schema} values={{}} onChange={vi.fn()} />);
    expect(screen.getByPlaceholderText(pseudo('column name'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['General', 'Preprocessing', 'fold', 'fold_strategy', 'index', 'session_id', 'normalize', 'kfold', 'stratifiedkfold', 'Number of folds.', 'Scale features.'],
    });
  });
});

describe('Spanish', () => {
  it('forecast settings and the algorithm list switch language', async () => {
    await act(() => setLanguage('es'));
    render(
      <ForecastSettings value={undefined} onChange={vi.fn()} rows={30} dateColumns={['month']} dateCandidates={['month']} />,
    );
    expect(screen.getByText('Configuración del pronóstico')).toBeInTheDocument();
    expect(screen.getByText('Horizonte de pronóstico')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Esta configuración necesita al menos 49 filas; este conjunto de datos tiene 30.');
  });
});
