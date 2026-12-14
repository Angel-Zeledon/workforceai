import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AlgorithmsStep } from './AlgorithmsStep';
import { trainBlocker } from './AlgorithmsStep.helpers';
import { AlgorithmsStepHarness, type HarnessProps } from './AlgorithmsStep.testHarness';
import type { ModelCard, ModelParameterCard, ModelSelection } from '@/api/types';

const modelMock = vi.fn();
vi.mock('@/api/endpoints', () => ({
  describeApi: { model: (task: string, id: string) => modelMock(task, id) },
}));

function card(id: string, name: string, family: string, hyper: ModelParameterCard[] = []): ModelCard {
  return {
    id,
    name,
    task: 'classification',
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

const MODELS = [
  card('rf', 'Random Forest', 'Trees & ensembles'),
  card('et', 'Extra Trees', 'Trees & ensembles'),
  card('lr', 'Logistic Regression', 'Linear models'),
  card('knn', 'K Neighbors', 'Neighbors'),
];

const RF_CARD = card('rf', 'Random Forest', 'Trees & ensembles', [
  p({ name: 'n_estimators', kind: 'int', default: 100, minimum: 10, maximum: 300 }),
  p({ name: 'criterion', kind: 'enum', default: 'gini', choices: ['gini', 'entropy'] }),
  p({ name: 'bootstrap', kind: 'bool', default: true }),
  p({ name: 'min_impurity', kind: 'float', default: 0 }),
  p({ name: 'max_features', kind: 'unknown', default: 'sqrt' }),
  p({ name: 'max_depth', kind: 'int', default: null, minimum: 1, maximum: 11 }),
  p({ name: 'solver', kind: 'str', default: 'auto' }),
  p({ name: 'class_weight', kind: 'enum', default: null, choices: [null, 'balanced'], group: 'Other parameters' }),
]);

function setup(
  selection: ModelSelection = { mode: 'single' },
  extra: Partial<HarnessProps> = {},
) {
  const task = 'classification' as const;
  const onTrain = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlgorithmsStepHarness
          task={task}
          models={MODELS}
          modelSelection={selection}
          onTrain={onTrain}
          {...extra}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onTrain };
}

beforeEach(() => {
  modelMock.mockReset();
  modelMock.mockResolvedValue(RF_CARD);
});

describe('AlgorithmsStep', () => {
  it('groups by family and filters by name or id', async () => {
    const user = userEvent.setup();
    setup();
    expect(screen.getByRole('heading', { name: 'Trees & ensembles' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Linear models' })).toBeInTheDocument();
    await user.type(screen.getByLabelText('Search algorithms'), 'knn');
    expect(screen.getByRole('checkbox', { name: 'K Neighbors' })).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: 'Random Forest' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Linear models' })).not.toBeInTheDocument();
  });

  it('disables the other task tabs with an explanatory tooltip', () => {
    setup();
    const regression = screen.getByRole('radio', { name: 'Regression' });
    expect(regression).toHaveAttribute('aria-disabled', 'true');
    expect(regression).toHaveAttribute('title', "This pipeline's task is Classification");
    expect(screen.getByRole('radio', { name: 'Classification' })).toBeChecked();
  });

  it('pre-selects models from the legacy shapes in Automatic mode', () => {
    setup({ mode: 'compare', include: ['rf', 'lr'] });
    expect(screen.getByText('2 algorithms selected')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Train 2 algorithms/ })).toBeEnabled();
    expect(screen.getAllByText("Uses the algorithm's default values.")).toHaveLength(2);
  });

  it('pre-selects the single model_id', () => {
    setup({ mode: 'single', model_id: 'knn' });
    expect(screen.getByText('1 algorithm selected')).toBeInTheDocument();
  });

  it('disables Train when nothing is selected', () => {
    setup();
    expect(screen.getByRole('button', { name: /Train 0 algorithms/ })).toBeDisabled();
  });

  it('trainBlocker names the reason training is not possible', () => {
    expect(trainBlocker('classification', { mode: 'single' }, 100)).toBe('algorithms.step.reasonNone');
    expect(trainBlocker('classification', { mode: 'compare', include: ['rf'] }, 100)).toBeNull();
    expect(trainBlocker('time_series', { mode: 'compare', include: ['rf'] }, 30)).toBe('algorithms.step.reasonSeries');
    expect(
      trainBlocker('regression', { mode: 'compare', include: ['rf'], validation: { fold_strategy: 'groupkfold' } }, 30),
    ).toBe('algorithms.step.reasonValidation');
  });

  it('hands every change up at once, so leaving the stage loses nothing', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AlgorithmsStep task="classification" models={MODELS} modelSelection={{ mode: 'single' }} onChange={onChange} />
      </QueryClientProvider>,
    );
    expect(onChange).not.toHaveBeenCalled();
    await user.click(screen.getByRole('checkbox', { name: 'Extra Trees' }));
    expect(onChange).toHaveBeenLastCalledWith({
      mode: 'compare',
      models: [{ id: 'et', recipe: { mode: 'auto' }, mode: 'auto', params: {} }],
    });
  });

  it('renders a control per parameter kind in Manual mode', async () => {
    const user = userEvent.setup();
    setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await user.click(within(rf).getByRole('radio', { name: 'Manual' }));
    expect(await within(rf).findByRole('slider', { name: 'n_estimators' })).toBeInTheDocument();
    expect(within(rf).getByRole('combobox', { name: 'criterion' })).toHaveDisplayValue('gini · default');
    expect(within(rf).getByRole('switch', { name: 'bootstrap' })).toBeChecked();
    expect(within(rf).getByRole('spinbutton', { name: 'min_impurity' })).toBeInTheDocument();
    expect(within(rf).getByRole('textbox', { name: 'max_features' })).toHaveValue('sqrt');
    // Non search-space params are behind the advanced toggle.
    expect(within(rf).queryByLabelText('class_weight')).not.toBeInTheDocument();
    await user.click(within(rf).getByRole('button', { name: /Advanced parameters \(1\)/ }));
    expect(within(rf).getByRole('combobox', { name: 'class_weight' })).toHaveDisplayValue('None · default');
  });

  it('sends only changed manual params when training', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf', 'lr'], n_select: 2 });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await user.click(within(rf).getByRole('radio', { name: 'Manual' }));
    const box = await within(rf).findByRole('spinbutton', { name: 'n_estimators value' });
    await user.clear(box);
    await user.type(box, '500');
    await user.tab();
    // Switching criterion back to default must not produce a param.
    await user.selectOptions(within(rf).getByRole('combobox', { name: 'criterion' }), 'entropy');
    await user.selectOptions(within(rf).getByRole('combobox', { name: 'criterion' }), 'gini · default');
    await user.click(screen.getByRole('button', { name: /Train 2 algorithms/ }));
    expect(onTrain).toHaveBeenCalledWith({
      mode: 'compare',
      n_select: 2,
      models: [
        { id: 'rf', mode: 'manual', params: { n_estimators: 500 } },
        { id: 'lr', mode: 'auto', params: {} },
      ],
    });
  });

  it('parses the unknown kind as a JSON literal on blur, falling back to the string', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await user.click(within(rf).getByRole('radio', { name: 'Manual' }));
    const box = await within(rf).findByRole('textbox', { name: 'max_features' });
    await user.clear(box);
    await user.type(box, '0.5');
    await user.tab();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[0]![0].models[0].params).toEqual({ max_features: 0.5 });
  });

  it('toggles selection from the list and removes a card', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByRole('checkbox', { name: 'Extra Trees' }));
    expect(screen.getByRole('region', { name: 'Extra Trees' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Remove Extra Trees' }));
    expect(screen.queryByRole('region', { name: 'Extra Trees' })).not.toBeInTheDocument();
  });

  async function openManual(user: ReturnType<typeof userEvent.setup>) {
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await user.click(within(rf).getByRole('radio', { name: 'Manual' }));
    await within(rf).findByRole('slider', { name: 'n_estimators' });
    return rf;
  }

  it('Reset to defaults clears manual overrides', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({
      mode: 'compare',
      models: [{ id: 'rf', mode: 'manual', params: { n_estimators: 250 } }],
    });
    const rf = await openManual(user);
    expect(within(rf).getByRole('spinbutton', { name: 'n_estimators value' })).toHaveValue(250);
    await user.click(within(rf).getByRole('button', { name: 'Reset to defaults' }));
    expect(within(rf).getByRole('spinbutton', { name: 'n_estimators value' })).toHaveValue(100);
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[0]![0].models[0].params).toEqual({});
  });

  it('keeps a None-default bounded param unset until picked, and the minimum is choosable', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf'] });
    const rf = await openManual(user);
    const box = within(rf).getByRole('spinbutton', { name: 'max_depth value' });
    expect(box).toHaveValue(null);
    expect(box).toHaveAttribute('placeholder', 'None');
    expect(within(rf).queryByRole('button', { name: 'Reset max_depth' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[0]![0].models[0].params).toEqual({});

    await user.type(box, '1');
    await user.tab();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[1]![0].models[0].params).toEqual({ max_depth: 1 });

    await user.clear(box);
    await user.tab();
    expect(box).toHaveValue(null);
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[2]![0].models[0].params).toEqual({});
  });

  it('per-parameter reset returns a param to unset', async () => {
    const user = userEvent.setup();
    setup({
      mode: 'compare',
      models: [{ id: 'rf', mode: 'manual', params: { max_depth: 5 } }],
    });
    const rf = await openManual(user);
    await user.click(within(rf).getByRole('button', { name: 'Reset max_depth' }));
    expect(within(rf).getByRole('spinbutton', { name: 'max_depth value' })).toHaveValue(null);
  });

  it('focus and blur on an untouched text box creates no override', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf'] });
    const rf = await openManual(user);
    await user.click(within(rf).getByRole('textbox', { name: 'max_features' }));
    await user.tab();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[0]![0].models[0].params).toEqual({});
  });

  it('maps Python literals in the unknown box and keeps str values verbatim', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf'] });
    const rf = await openManual(user);
    const mf = within(rf).getByRole('textbox', { name: 'max_features' });
    await user.clear(mf);
    await user.type(mf, 'None');
    await user.tab();
    const solver = within(rf).getByRole('textbox', { name: 'solver' });
    await user.clear(solver);
    await user.type(solver, '123');
    await user.tab();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain.mock.calls[0]![0].models[0].params).toEqual({
      max_features: null,
      solver: '123',
    });
  });

  it('makes a 422 on an Advanced parameter visible by expanding the card and section', async () => {
    const user = userEvent.setup();
    const detail = "model 'rf' parameter 'class_weight': 'x' is not one of [None, 'balanced']";
    const Harness = () => {
      const [err, setErr] = useState<unknown>(null);
      return (
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter>
            <AlgorithmsStepHarness
              task="classification"
              models={MODELS}
              modelSelection={{ mode: 'compare', include: ['rf'] }}
              onTrain={() => setErr({ response: { data: { detail } } })}
              trainError={err}
            />
          </MemoryRouter>
        </QueryClientProvider>
      );
    };
    render(<Harness />);
    const rf = await openManual(user);
    await user.click(within(rf).getByRole('button', { name: /Collapse Random Forest/ }));
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(await within(rf).findByRole('combobox', { name: 'class_weight' })).toBeVisible();
    expect(within(rf).getByRole('alert')).toHaveTextContent(/class_weight/);
  });

  it('falls back to a card-level message when the parameter is not rendered', async () => {
    setup(
      { mode: 'compare', include: ['rf'] },
      { trainError: { response: { data: { detail: "model 'rf' parameter 'ghost': bad" } } } },
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(/ghost/);
  });

  it('sends per-algorithm tuning and omits it for None', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', include: ['rf', 'lr'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await within(rf).findByRole('radiogroup', { name: 'Random Forest tuning' });
    await user.click(within(rf).getByRole('radio', { name: 'Random search' }));
    const iters = within(rf).getByRole('spinbutton', { name: 'Iterations' });
    await user.clear(iters);
    await user.type(iters, '25');
    await user.click(screen.getByRole('button', { name: /Train 2 algorithms/ }));
    expect(onTrain).toHaveBeenCalledWith({
      mode: 'compare',
      models: [
        { id: 'rf', mode: 'auto', params: {}, tuning: { method: 'random', folds: 5, n_iter: 25 } },
        { id: 'lr', mode: 'auto', params: {} },
      ],
    });
  });

  it('grid search has no iterations box and folds are editable', async () => {
    const user = userEvent.setup();
    setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await within(rf).findByRole('radiogroup', { name: 'Random Forest tuning' });
    await user.click(within(rf).getByRole('radio', { name: 'Grid search' }));
    expect(within(rf).queryByRole('spinbutton', { name: 'Iterations' })).not.toBeInTheDocument();
    expect(within(rf).getByRole('spinbutton', { name: 'CV folds' })).toHaveValue(5);
  });

  it('disables tuning when the algorithm has no search space', async () => {
    modelMock.mockResolvedValue(
      card('rf', 'Random Forest', 'Trees & ensembles', [
        p({ name: 'other', kind: 'int', default: 1, group: 'Other parameters' }),
      ]),
    );
    setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    expect(await within(rf).findByText('This algorithm has no search space to tune.')).toBeInTheDocument();
    expect(within(rf).getByRole('radio', { name: 'Random search' })).toHaveAttribute('aria-disabled', 'true');
  });

  it('drops a chosen tuning from the payload once every searchable parameter is manual', async () => {
    const user = userEvent.setup();
    modelMock.mockResolvedValue(
      card('rf', 'Random Forest', 'Trees & ensembles', [
        p({ name: 'n_estimators', kind: 'int', default: 100, minimum: 10, maximum: 300 }),
        p({ name: 'other', kind: 'int', default: 1, group: 'Other parameters' }),
      ]),
    );
    const { onTrain } = setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    await within(rf).findByRole('radiogroup', { name: 'Random Forest tuning' });
    await user.click(within(rf).getByRole('radio', { name: 'Random search' }));
    await user.click(within(rf).getByRole('radio', { name: 'Manual' }));
    const box = await within(rf).findByRole('spinbutton', { name: 'n_estimators value' });
    await user.clear(box);
    await user.type(box, '500');
    await user.tab();
    expect(await within(rf).findByText('Every searchable parameter is set manually.')).toBeInTheDocument();
    expect(within(rf).getByRole('radio', { name: 'None' })).toBeChecked();
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm$/ }));
    expect(onTrain).toHaveBeenCalledWith({
      mode: 'compare',
      models: [{ id: 'rf', mode: 'manual', params: { n_estimators: 500 } }],
    });
  });

  it('disables tuning with a reason when the catalogue card fails to load', async () => {
    modelMock.mockRejectedValue(new Error('boom'));
    setup({ mode: 'compare', include: ['rf'] });
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    expect(
      await within(rf).findByText("Couldn't load this algorithm's parameters."),
    ).toBeInTheDocument();
    expect(within(rf).getByRole('radio', { name: 'Grid search' })).toHaveAttribute('aria-disabled', 'true');
  });

  it('fetches the catalogue card once per selected algorithm and never for none', async () => {
    const user = userEvent.setup();
    setup();
    expect(modelMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole('checkbox', { name: 'Random Forest' }));
    await within(screen.getByRole('region', { name: 'Random Forest' })).findByRole('radiogroup', {
      name: 'Random Forest tuning',
    });
    expect(modelMock).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: /Collapse Random Forest/ }));
    await user.click(screen.getByRole('button', { name: /Expand Random Forest/ }));
    expect(modelMock).toHaveBeenCalledTimes(1);
  });
});
