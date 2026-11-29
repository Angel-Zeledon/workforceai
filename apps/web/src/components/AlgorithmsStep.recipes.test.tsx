import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ModelCard, ModelSelection, ModelTraits, TaskType } from '@/api/types';
import { i18n } from '@/i18n';
import type { PipelineSpecStep } from '@/api/types';
import { AlgorithmsStepHarness } from './AlgorithmsStep.testHarness';

vi.mock('@/api/endpoints', () => ({
  describeApi: { model: vi.fn().mockResolvedValue({ hyperparameters: [] }) },
}));

const traits = (over: Partial<ModelTraits>): ModelTraits => ({
  scale_sensitive: false,
  tree_based: false,
  needs_non_negative: false,
  handles_categorical_natively: false,
  handles_missing_natively: false,
  reason: 'not_assessed',
  ...over,
});

function card(id: string, name: string, t?: ModelTraits, task: TaskType = 'classification'): ModelCard {
  return {
    id,
    name,
    task,
    description: '',
    library: 'sklearn',
    gpu_enabled: false,
    is_turbo: true,
    is_available: true,
    hyperparameters: [],
    tags: [],
    family: 'Family',
    traits: t,
  };
}

const MODELS = [
  card('knn', 'K Neighbors', traits({ scale_sensitive: true, reason: 'distance_based' })),
  card('rf', 'Random Forest', traits({ tree_based: true, reason: 'tree_splits' })),
];
const VARIANTS = [{ id: 'robust', name: 'Robust scaling', steps: [] }];

function setup(
  selection: ModelSelection,
  task: TaskType = 'classification',
  extra: { datasetColumns?: never[]; steps?: PipelineSpecStep[]; target?: string } = {},
) {
  const onTrain = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <AlgorithmsStepHarness
          task={task}
          models={task === 'classification' ? MODELS : MODELS.map((m) => ({ ...m, task }))}
          modelSelection={selection}
          onTrain={onTrain}
          {...extra}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onTrain };
}

const auto = (id: string) => ({ id, mode: 'auto' as const, params: {}, recipe: { mode: 'auto' as const } });

const COLS = [
  { name: 'age', kind: 'numeric', unique: 50 },
  { name: 'income', kind: 'numeric', unique: 80 },
  { name: 'y', kind: 'categorical', unique: 2 },
];
const scaler = (columns: string[]): PipelineSpecStep => ({ id: 's1', type: 'standard_scaler', columns, params: {}, enabled: true });

describe('AlgorithmsStep recipes: base already scales', () => {
  afterEach(async () => {
    await i18n.changeLanguage('en');
  });

  it('says plainly that Automatic adds nothing when the base scales every numeric column', () => {
    setup({ mode: 'compare', models: [auto('knn')] }, 'classification', {
      datasetColumns: COLS as never[],
      steps: [scaler(['age', 'income'])],
      target: 'y',
    });
    expect(screen.getByTestId('algorithm-recipe')).toHaveTextContent(
      'Automatic · same as the base: it already scales',
    );
  });

  it('keeps saying it adds scaling when a numeric column is not scaled', () => {
    setup({ mode: 'compare', models: [auto('knn')] }, 'classification', {
      datasetColumns: COLS as never[],
      steps: [scaler(['age'])],
      target: 'y',
    });
    expect(screen.getByTestId('algorithm-recipe')).toHaveTextContent('Automatic · base + Standardise');
  });

  it('says it in Spanish', async () => {
    await i18n.changeLanguage('es');
    setup({ mode: 'compare', models: [auto('knn')] }, 'classification', {
      datasetColumns: COLS as never[],
      steps: [scaler(['age', 'income'])],
      target: 'y',
    });
    expect(screen.getByTestId('algorithm-recipe')).toHaveTextContent('Automática · igual que la base: ya escala');
  });
});

describe('AlgorithmsStep recipes', () => {
  it('says what Automatic does for each algorithm', () => {
    setup({ mode: 'compare', models: [auto('knn'), auto('rf')] });
    const knn = screen.getByRole('region', { name: 'K Neighbors' });
    expect(within(knn).getByTestId('algorithm-recipe')).toHaveTextContent(
      'Transformations: Automatic · base + Standardise',
    );
    const rf = screen.getByRole('region', { name: 'Random Forest' });
    expect(within(rf).getByTestId('algorithm-recipe')).toHaveTextContent('Automatic · base without scaling');
  });

  it('new algorithms start with Automatic', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'single' });
    await user.click(screen.getByRole('checkbox', { name: 'K Neighbors' }));
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm/ }));
    expect(onTrain.mock.calls[0]![0].models).toEqual([
      { id: 'knn', recipe: { mode: 'auto' }, mode: 'auto', params: {} },
    ]);
  });

  it('a saved pipeline keeps Base and suggests trying Automatic', () => {
    setup({ mode: 'compare', models: [{ id: 'knn', mode: 'auto', params: {} }] });
    const knn = screen.getByRole('region', { name: 'K Neighbors' });
    expect(within(knn).getByRole('combobox', { name: 'Transformations for K Neighbors' })).toHaveDisplayValue('Base');
    expect(within(knn).getByTestId('recipe-legacy-hint')).toHaveTextContent('Try Automatic');
  });

  it('changes the recipe of one algorithm to a variant', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', models: [auto('knn')], recipe_variants: VARIANTS });
    const select = screen.getByRole('combobox', { name: 'Transformations for K Neighbors' });
    await user.selectOptions(select, 'Robust scaling');
    await user.click(screen.getByRole('button', { name: /Train 1 algorithm/ }));
    const sent = onTrain.mock.calls[0]![0];
    expect(sent.models[0].recipe).toEqual({ mode: 'custom', variant_id: 'robust' });
    // The variants travel with the selection.
    expect(sent.recipe_variants).toEqual(VARIANTS);
  });

  it('adds the same algorithm again with another recipe', async () => {
    const user = userEvent.setup();
    const { onTrain } = setup({ mode: 'compare', models: [auto('knn')], recipe_variants: VARIANTS });
    await user.click(screen.getByRole('button', { name: /Add again with another recipe/ }));
    expect(screen.getByRole('region', { name: 'K Neighbors (Automatic)' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'K Neighbors (Base)' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Train 2 algorithms/ }));
    expect(onTrain.mock.calls[0]![0].models.map((m: { recipe: unknown }) => m.recipe)).toEqual([
      { mode: 'auto' },
      { mode: 'base' },
    ]);
  });

  it('does not let two cards of one algorithm share a recipe', async () => {
    const user = userEvent.setup();
    setup({ mode: 'compare', models: [auto('knn')], recipe_variants: VARIANTS });
    await user.click(screen.getByRole('button', { name: /Add again with another recipe/ }));
    const base = screen.getByRole('combobox', { name: 'Transformations for K Neighbors (Base)' });
    expect(within(base).getByRole('option', { name: 'Automatic' })).toBeDisabled();
    expect(within(base).getByRole('option', { name: 'Robust scaling' })).toBeEnabled();
  });

  it('explains the choice in one sentence', async () => {
    const user = userEvent.setup();
    setup({ mode: 'compare', models: [auto('knn')] });
    await user.click(screen.getByRole('button', { name: 'Why these transformations for K Neighbors' }));
    expect(await screen.findByText(/compares distances between rows/)).toBeInTheDocument();
  });

  it('shows no recipes for time series', () => {
    setup({ mode: 'compare', models: [{ id: 'knn', mode: 'auto', params: {} }] }, 'time_series');
    expect(screen.queryByTestId('algorithm-recipe')).not.toBeInTheDocument();
  });

  it('read-only: nothing can be changed', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <AlgorithmsStepHarness
            task="classification"
            models={MODELS}
            modelSelection={{ mode: 'compare', models: [auto('knn')] }}
            disabled
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole('combobox', { name: 'Transformations for K Neighbors' })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Add again with another recipe/ })).toBeDisabled();
  });
});
