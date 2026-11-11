import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AlgorithmsStep } from './AlgorithmsStep';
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
  p({ name: 'class_weight', kind: 'enum', default: null, choices: [null, 'balanced'], group: 'Other parameters' }),
]);

function setup(selection: ModelSelection = { mode: 'single' }, task: 'classification' = 'classification') {
  const onTrain = vi.fn();
  const onCancel = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlgorithmsStep
          task={task}
          models={MODELS}
          modelSelection={selection}
          onTrain={onTrain}
          onCancel={onCancel}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onTrain, onCancel };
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
    expect(modelMock).not.toHaveBeenCalled();
  });

  it('pre-selects the single model_id', () => {
    setup({ mode: 'single', model_id: 'knn' });
    expect(screen.getByText('1 algorithm selected')).toBeInTheDocument();
  });

  it('disables Train when nothing is selected', () => {
    setup();
    expect(screen.getByRole('button', { name: /Train 0 algorithms/ })).toBeDisabled();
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
});
