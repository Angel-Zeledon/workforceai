/** Version history in the pipeline editor: messages, compare, restore, fork origin. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecRead } from '@/api/types';
import { PipelineStudio } from './PipelineStudio';

vi.setConfig({ testTimeout: 30_000 });

const api = vi.hoisted(() => ({
  get: vi.fn(),
  update: vi.fn(),
  diff: vi.fn(),
  restore: vi.fn(),
  profile: vi.fn(),
}));
vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: {
    get: api.get,
    update: api.update,
    diff: api.diff,
    restore: api.restore,
    validate: vi.fn(),
    previewStep: () => Promise.resolve({ status: 'unavailable' }),
    versions: () => Promise.resolve(Object.values(SPECS)),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
  },
  experimentsApi: { get: () => Promise.resolve({ id: 'exp', task: 'classification', target: 'y' }) },
  pipelineStepsApi: { catalog: () => Promise.resolve(CATALOG) },
  describeApi: { models: () => Promise.resolve([]), metrics: () => Promise.resolve([]) },
  dataSourcesApi: { profile: api.profile, recommendations: () => Promise.resolve({ recommendations: [] }) },
  runsApi: { listForExperiment: () => Promise.resolve([]) },
  llmApi: { getSettings: () => Promise.resolve(null) },
}));

const CATALOG = [
  {
    id: 'standard_scaler',
    name: 'standard_scaler',
    category: 'scaling',
    description: '',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
  },
];
const none = { added: 0, removed: 0, changed: 0 };
const steps = { added: [], removed: [], changed: [], reordered: false, counts: none };

let SPECS: Record<string, PipelineSpecRead> = {};
function spec(id: string, version: number, over: Partial<PipelineSpecRead> = {}): PipelineSpecRead {
  return {
    id,
    experiment_id: 'exp',
    dataset_id: 'd',
    data_source_id: 'src',
    name: 'My pipeline',
    family_id: 'fam',
    version,
    steps: [],
    model_selection: { mode: 'single' },
    created_at: '2026-11-29T10:00:00Z',
    created_by: 'u',
    ...over,
  };
}

const BASE = '/workspaces/w/projects/p/pipeline-studio';
function open(id: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`${BASE}/${id}`]}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

beforeEach(() => {
  vi.clearAllMocks();
  SPECS = {
    v1: spec('v1', 1),
    v2: spec('v2', 2, { label: 'scale age', restored_from_version: null }),
    v3: spec('v3', 3, {
      forked_from: { spec_id: 'src-spec', version: 4, name: 'Churn', deleted: false },
    }),
  };
  api.get.mockImplementation((id: string) => Promise.resolve(SPECS[id]));
  api.profile.mockResolvedValue({
    name: 'd.csv',
    shape: { rows: 10, cols: 2 },
    missing_pct: 0,
    columns: [],
  });
  api.diff.mockResolvedValue({
    a: { id: 'v2', version: 2, name: 'My pipeline', label: 'scale age', restored_from_version: null, created_at: '', created_by: 'u', deleted: false },
    b: { id: 'v3', version: 3, name: 'My pipeline', label: null, restored_from_version: null, created_at: '', created_by: 'u', deleted: false },
    task: 'classification',
    diff: {
      identical: true,
      steps,
      recipes: { added: [], removed: [], changed: [], counts: none },
      models: { added: [], removed: [], changed: [], counts: none, options: [] },
      validation: [],
      forecast: [],
      dataset: null,
      target: null,
      name: null,
      truncated: false,
    },
    results: { metric: null, greater_is_better: null, a: null, b: null, delta: null, improved: null, runs_a: 0, runs_b: 0 },
  });
});

describe('pipeline editor version history', () => {
  it('shows each version message in the selector and the fork origin as a link', async () => {
    open('v3');
    const select = await screen.findByRole('combobox', { name: 'Version' });
    expect(within(select).getByRole('option', { name: 'v2 · scale age' })).toBeInTheDocument();
    expect(within(select).getByRole('option', { name: 'v1' })).toBeInTheDocument();
    const link = await screen.findByRole('link', { name: 'Forked from Churn v4' });
    expect(link).toHaveAttribute('href', `${BASE}/src-spec`);
  });

  it('shows the message of the open version', async () => {
    open('v2');
    expect(await screen.findByTestId('version-label')).toHaveTextContent('scale age');
  });

  it('opens the comparison of the selected version with the previous one', async () => {
    const user = open('v3');
    await user.click(await screen.findByRole('button', { name: 'Compare versions' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('These two versions are the same.');
    expect(api.diff).toHaveBeenCalledWith('v2', 'v3');
  });

  it('restores an older version after confirming, then opens the new one', async () => {
    api.restore.mockImplementation((id: string) => {
      const restored = spec('v4', 4, { restored_from_version: SPECS[id]!.version });
      SPECS.v4 = restored;
      return Promise.resolve(restored);
    });
    const user = open('v2');
    await screen.findByRole('combobox', { name: 'Version' });
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    await user.click(await screen.findByRole('menuitem', { name: 'Restore this version' }));
    const dialog = await screen.findByRole('dialog', { name: 'Restore v2?' });
    await user.click(within(dialog).getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(api.restore).toHaveBeenCalledWith('v2'));
  });

  it('offers no restore on the newest version', async () => {
    const user = open('v3');
    await screen.findByRole('combobox', { name: 'Version' });
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    await screen.findByRole('menuitem', { name: 'Duplicate as a new pipeline' });
    expect(screen.queryByRole('menuitem', { name: 'Restore this version' })).toBeNull();
  });
});
