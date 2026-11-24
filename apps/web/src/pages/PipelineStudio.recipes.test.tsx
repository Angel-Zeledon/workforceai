/** Recipes in the pipeline page: variants of the columns, per-model recipes, saved with the pipeline. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecRead } from '@/api/types';
import { resetPlaces } from '@/nav/pipelinePlaces';
import { useAuthStore } from '@/state/auth';
import { PipelineStudio } from './PipelineStudio';

vi.setConfig({ testTimeout: 40_000 });

const api = vi.hoisted(() => ({
  update: vi.fn(),
  access: vi.fn(),
  spec: { current: null as unknown },
  task: { current: 'classification' },
}));
vi.mock('@/api/projectState', () => ({
  projectStateApi: { list: async () => [], get: async () => ({ value: null }), put: async () => ({}), remove: async () => undefined },
}));
vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: {
    get: () => Promise.resolve(api.spec.current),
    versions: () => Promise.resolve([api.spec.current]),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
    update: api.update,
  },
  projectMembersApi: { access: api.access },
  datasetsApi: { list: () => Promise.resolve([]), refresh: () => Promise.resolve({ id: 'dv9' }) },
  experimentsApi: {
    get: () =>
      Promise.resolve({ id: 'exp', name: 'pipeline-studio:P', task: api.task.current, target: 'y' }),
  },
  pipelineStepsApi: { catalog: () => Promise.resolve([]) },
  describeApi: {
    models: () => Promise.resolve([{ id: 'lr', name: 'Logistic Regression', task: 'classification', hyperparameters: [] }]),
    model: () => Promise.resolve({ hyperparameters: [] }),
    metrics: () => Promise.resolve([]),
  },
  dataSourcesApi: {
    get: () => Promise.resolve({ id: 'src', name: 'd.csv' }),
    list: () => Promise.resolve([]),
    profile: () => Promise.resolve(PROFILE),
    recommendations: () => Promise.resolve({ recommendations: [] }),
  },
  deploymentsApi: { list: () => Promise.resolve([]) },
  runsApi: {
    listForExperiment: () => Promise.resolve([]),
    get: vi.fn(),
    trials: vi.fn(),
    ensembleOptions: () => Promise.resolve({ supported: false, reason: null, trials: [], min_members: 2, max_members: 10 }),
  },
  llmApi: { getSettings: () => Promise.resolve(null) },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));

const STEP = { id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true };
const spec = (over: Partial<PipelineSpecRead> = {}): PipelineSpecRead => ({
  id: 'spec',
  experiment_id: 'exp',
  dataset_id: 'd',
  data_source_id: 'src',
  name: 'P',
  family_id: 'fam',
  version: 1,
  steps: [STEP],
  model_selection: { mode: 'single' },
  created_at: '',
  created_by: 'u',
  ...over,
});
const PROFILE = {
  name: 'd.csv',
  shape: { rows: 891, cols: 2 },
  missing_pct: 0,
  duplicates: 0,
  columns: ['age', 'y'].map((name) => ({
    name,
    dtype: 'float64',
    kind: 'numeric',
    missing: 0,
    missing_pct: 0,
    unique: 9,
    cardinality_pct: 0.1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [1],
  })),
  warnings: [],
  sample: [{ age: 31, y: 1 }],
};

const BASE = '/workspaces/w/projects/p/pipeline-studio/spec';
function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}
function open(search = '?step=columns') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`${BASE}${search}`]}>
        <Where />
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}
const where = () => screen.getByTestId('where').textContent ?? '';

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  resetPlaces();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  api.spec.current = spec();
  api.task.current = 'classification';
  api.access.mockResolvedValue({ can_edit: true, can_manage: true });
  api.update.mockImplementation((_id: string, body: Partial<PipelineSpecRead>) =>
    Promise.resolve({ ...(api.spec.current as PipelineSpecRead), ...body, version: 2 }),
  );
});

describe('recipes in the pipeline page', () => {
  it('a new variant copies the base, says it is being edited, and is saved with the pipeline', async () => {
    const user = open();
    await user.click(await screen.findByRole('button', { name: 'New variant' }));
    const dialog = await screen.findByRole('dialog');
    const input = within(dialog).getByLabelText('Name');
    await user.clear(input);
    await user.type(input, 'Robust');
    await user.click(within(dialog).getByRole('button', { name: 'Create variant' }));

    expect(await screen.findByTestId('recipe-banner')).toHaveTextContent(
      'You are editing the variant "Robust"; the base is unchanged.',
    );
    expect(where()).toContain('recipe=robust');

    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(api.update).toHaveBeenCalled());
    const body = api.update.mock.calls[0]![1];
    expect(body.steps).toEqual([STEP]);
    expect(body.model_selection.recipe_variants).toEqual([{ id: 'robust', name: 'Robust', steps: [STEP] }]);
  });

  it('switching back to the base removes the banner', async () => {
    api.spec.current = spec({
      model_selection: { mode: 'single', recipe_variants: [{ id: 'robust', name: 'Robust', steps: [] }] },
    });
    const user = open('?step=columns&recipe=robust');
    expect(await screen.findByTestId('recipe-banner')).toBeInTheDocument();
    // Opening a variant that is saved is not a change.
    expect(screen.getByRole('button', { name: 'Save version' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Base (all algorithms)' }));
    await waitFor(() => expect(screen.queryByTestId('recipe-banner')).not.toBeInTheDocument());
    expect(where()).not.toContain('recipe=');
  });

  it('deleting a variant asks first and brings its models back to the base', async () => {
    api.spec.current = spec({
      model_selection: {
        mode: 'compare',
        models: [{ id: 'lr', mode: 'auto', params: {}, recipe: { mode: 'custom', variant_id: 'robust' } }],
        recipe_variants: [{ id: 'robust', name: 'Robust', steps: [] }],
      },
    });
    const user = open('?step=columns&recipe=robust');
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('1 model that used it goes back to the base steps.');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await user.click(await screen.findByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(api.update).toHaveBeenCalled());
    const selection = api.update.mock.calls[0]![1].model_selection;
    expect(selection.recipe_variants).toBeUndefined();
    expect(selection.models[0].recipe).toBeUndefined();
  });

  it('the Train summary lists each model with its recipe', async () => {
    api.spec.current = spec({
      model_selection: {
        mode: 'compare',
        models: [
          { id: 'lr', mode: 'auto', params: {}, recipe: { mode: 'auto' } },
          { id: 'lr', mode: 'auto', params: {} },
        ],
      },
    });
    open('?step=train');
    expect(await screen.findByText(/Logistic Regression × Automatic/)).toBeInTheDocument();
    expect(screen.getByText(/Logistic Regression × Base/)).toBeInTheDocument();
  });

  it('viewers can look at variants but not create or delete them', async () => {
    api.access.mockResolvedValue({ can_edit: false, can_manage: false });
    api.spec.current = spec({
      model_selection: { mode: 'single', recipe_variants: [{ id: 'robust', name: 'Robust', steps: [] }] },
    });
    open('?step=columns&recipe=robust');
    expect(await screen.findByTestId('recipe-banner')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New variant' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
  });

  it('forecasting has no recipes and says why', async () => {
    api.task.current = 'time_series';
    open();
    expect(await screen.findByTestId('recipes-forecast-note')).toHaveTextContent('Recipes are not used for forecasting');
    expect(screen.queryByRole('button', { name: 'New variant' })).not.toBeInTheDocument();
  });
});
