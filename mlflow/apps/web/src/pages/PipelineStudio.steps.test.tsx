/** The whole pipeline in one page: its six steps, in place, and coming back to where one was. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecRead } from '@/api/types';
import { mergeIntoPlaces, resetPlaces } from '@/nav/pipelinePlaces';
import { useAuthStore } from '@/state/auth';
import { PipelineStudio } from './PipelineStudio';

vi.setConfig({ testTimeout: 40_000 });

const api = vi.hoisted(() => ({
  runs: vi.fn(),
  run: vi.fn(),
  trials: vi.fn(),
  deployments: vi.fn(),
  clone: vi.fn(),
  access: vi.fn(),
}));
vi.mock('@/api/projectState', () => ({
  projectStateApi: { list: async () => [], get: async () => ({ value: null }), put: async () => ({}), remove: async () => undefined },
}));
vi.mock('@/api/endpoints', () => ({
  autofeApi: {},
  pipelineSpecsApi: {
    get: () => Promise.resolve(SPEC),
    versions: () => Promise.resolve([SPEC]),
    recommendationDismissals: () => Promise.resolve({ rules: [] }),
    clone: api.clone,
  },
  projectMembersApi: { access: api.access },
  datasetsApi: { list: () => Promise.resolve([{ id: 'dv9', version: 1 }]), refresh: () => Promise.resolve({ id: 'dv9' }) },
  experimentsApi: { get: () => Promise.resolve({ id: 'exp', name: 'pipeline-studio:P', task: 'classification', target: 'y' }) },
  pipelineStepsApi: { catalog: () => Promise.resolve([]) },
  describeApi: { models: () => Promise.resolve([]), metrics: () => Promise.resolve([]) },
  dataSourcesApi: {
    get: () => Promise.resolve({ id: 'src', name: 'd.csv' }),
    list: () =>
      Promise.resolve([
        { id: 'src', name: 'd.csv', kind: 'csv_upload' },
        { id: 'src2', name: 'other.csv', kind: 'csv_upload' },
      ]),
    profile: () => Promise.resolve(PROFILE),
    recommendations: () => Promise.resolve({ recommendations: [] }),
  },
  deploymentsApi: { list: api.deployments },
  runsApi: {
    listForExperiment: api.runs,
    get: api.run,
    trials: api.trials,
    ensembleOptions: () => Promise.resolve({ supported: false, reason: null, trials: [], min_members: 2, max_members: 10 }),
  },
  llmApi: { getSettings: () => Promise.resolve(null) },
}));
vi.mock('@/pages/TrialDetail', () => ({ TrialView: ({ trialId }: { trialId: string }) => <p>model page {trialId}</p> }));
vi.mock('@/components/RunTrainingPanel', () => ({
  RunTrainingPanel: ({ runId }: { runId: string }) => <p>training of {runId}</p>,
}));
vi.mock('@/components/EventLogDrawer', () => ({ EventLogDrawer: () => null }));
vi.mock('@/components/deploy/DeployExportPanel', () => ({
  DeployExportPanel: ({ runId, defaultTrialId, initialTab }: { runId: string; defaultTrialId?: string; initialTab?: string }) => (
    <p>{`deploy form ${runId} ${defaultTrialId} ${initialTab}`}</p>
  ),
}));
vi.mock('@/components/deploy/UseEndpointCard', () => ({ UseEndpointCard: ({ slug }: { slug: string }) => <p>url of {slug}</p> }));
vi.mock('@/components/PredictTester', () => ({ PredictTester: () => <p>test box</p> }));
vi.mock('react-plotly.js', () => ({ default: () => null }));

const SPEC: PipelineSpecRead = {
  id: 'spec',
  experiment_id: 'exp',
  dataset_id: 'd',
  data_source_id: 'src',
  name: 'P',
  family_id: 'fam',
  version: 1,
  steps: [],
  model_selection: { mode: 'single' },
  created_at: '',
  created_by: 'u',
};
const PROFILE = {
  name: 'd.csv',
  shape: { rows: 891, cols: 2 },
  missing_pct: 2,
  duplicates: 3,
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
  warnings: [{ kind: 'high_missing', severity: 'warn', column: 'age', message: 'Many empty cells.' }],
  sample: [{ age: 31, y: 1 }],
};
const run = (id: string, at: string, status = 'succeeded') => ({
  id,
  experiment_id: 'exp',
  project_id: 'p',
  workspace_id: 'w',
  status,
  started_at: at,
  finished_at: null,
  duration_ms: 1000,
  error: null,
  snapshot: { task: 'classification' },
  created_at: at,
  created_by: 'u',
  pipeline_spec_id: 'spec',
  pipeline_spec_version: 1,
});
const trial = (id: string, accuracy: number) => ({
  id,
  model_id: id,
  name: id,
  status: 'succeeded',
  metrics: { Accuracy: accuracy },
  duration_ms: 10,
  size_bytes: 10,
  error: null,
  has_artifact: true,
  rank: null,
});

const BASE = '/workspaces/w/projects/p/pipeline-studio/spec';
function Shell() {
  const { pathname, search } = useLocation();
  const nav = useNavigate();
  return (
    <>
      <output data-testid="where">{pathname + search}</output>
      <button type="button" onClick={() => nav(-1)}>
        browser back
      </button>
      <button type="button" onClick={() => nav('/elsewhere')}>
        leave
      </button>
      <button type="button" onClick={() => nav(BASE)}>
        open pipeline
      </button>
    </>
  );
}
function open(search = '') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`${BASE}${search}`]}>
        <Shell />
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId" element={<PipelineStudio />} />
          <Route path="*" element={<p>another page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}
const where = () => screen.getByTestId('where').textContent;
const step = (key: string) => screen.findByTestId(`stage-${key}`, {}, { timeout: 10000 });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  resetPlaces();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  api.runs.mockResolvedValue([run('old', '2026-11-01'), run('new', '2026-11-02')]);
  api.run.mockImplementation((id: string) => Promise.resolve(run(id, '2026-11-02')));
  api.trials.mockImplementation((id: string) =>
    Promise.resolve({ run_id: id, items: id === 'new' ? [trial('lr', 0.9), trial('nb', 0.8)] : [trial('dt', 0.7)] }),
  );
  api.deployments.mockResolvedValue([]);
  api.clone.mockResolvedValue({ ...SPEC, id: 'copy', family_id: 'fam2' });
  api.access.mockResolvedValue({ can_edit: true, can_manage: true });
});

describe('the pipeline page', () => {
  it('has its six steps in order; every one opens in place and says where you are', async () => {
    const user = open();
    const list = await screen.findByTestId('stage-list', {}, { timeout: 10000 });
    ['1. Data', '2. Columns', '3. Algorithms', '4. Train', '5. Results', '6. Deploy'].forEach((label, i) =>
      expect(within(list).getAllByRole('button')[i]).toHaveTextContent(label),
    );
    for (const [key, heading] of [
      ['data', 'Data'],
      ['columns', 'What to do with each column'],
      ['models', 'Which models to try'],
      ['train', 'Train'],
      ['results', 'Results'],
      ['deploy', 'Deploy'],
    ] as const) {
      await user.click(await step(key));
      expect(await screen.findByRole('heading', { level: 2, name: heading }, { timeout: 10000 })).toBeInTheDocument();
      expect(await step(key)).toHaveAttribute('aria-current', 'page');
      await waitFor(
        () => {
          expect(where()).toContain(`${BASE}?`);
          expect(where()).toContain(`step=${key}`);
        },
        { timeout: 10000 },
      );
    }
    await user.click(screen.getByText('browser back'));
    await waitFor(() => expect(where()).toContain('step=results'), { timeout: 10000 });
  });

  it('Data: what it is, what it predicts, the warnings and some rows', async () => {
    const user = open('?step=data');
    expect((await screen.findAllByText('d.csv')).length).toBeGreaterThan(0);
    expect(screen.getByText('891')).toBeInTheDocument();
    expect(screen.getByText('1 warning')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '31' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Explore it in Data' })).toHaveAttribute(
      'href',
      '/workspaces/w/datasets/src/profile?project=p',
    );
    await user.click(screen.getByRole('button', { name: 'Use another dataset' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('copy of the pipeline (version 1, the last one saved)');
    const make = within(dialog).getByRole('button', { name: 'Make the copy and open it' });
    expect(make).toBeDisabled();
    const select = within(dialog).getByRole('combobox');
    await within(select).findByRole('option', { name: 'other.csv' });
    // The dataset in use is not offered.
    expect(within(select).queryByRole('option', { name: 'd.csv' })).not.toBeInTheDocument();
    await user.selectOptions(select, 'src2');
    await user.click(make);
    await waitFor(() => expect(where()).toBe('/workspaces/w/projects/p/pipeline-studio/copy?step=data'));
    expect(api.clone).toHaveBeenCalledWith('spec', expect.objectContaining({ dataset_id: 'dv9' }));
  });

  it('the runs failing to load is said in Results and Deploy, with Retry', async () => {
    api.runs.mockRejectedValueOnce(new Error('boom'));
    const user = open('?step=results');
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded');
    expect(screen.queryByTestId('stage-blocked')).not.toBeInTheDocument();
    expect(await step('results')).not.toHaveTextContent('Train first');
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('link', { name: 'lr' })).toBeInTheDocument();
  });

  it('viewers see the endpoints but not the deploy form', async () => {
    api.access.mockResolvedValue({ can_edit: false, can_manage: false });
    open('?step=deploy');
    expect(await screen.findByText('Only project editors can deploy a model.')).toBeInTheDocument();
    expect(screen.queryByText(/deploy form/)).not.toBeInTheDocument();
  });

  it('what another device left does not move the page once it was touched', async () => {
    const user = open();
    await screen.findByTestId('stage-list');
    await user.click(await screen.findByRole('heading', { name: 'What to do with each column' }));
    act(() =>
      mergeIntoPlaces('u1', 'p', { v: 1, places: { fam: { search: 'step=results', at: Date.now() + 1000 } } }),
    );
    expect(await step('columns')).toHaveAttribute('aria-current', 'page');
    expect(where()).toBe(BASE);
  });

  it('Train shows the training of a run; Results shows its models; the run is shared', async () => {
    const user = open('?step=train');
    expect(await screen.findByText('training of new')).toBeInTheDocument();
    await user.selectOptions(screen.getByRole('combobox', { name: /^Run/ }), 'old');
    expect(await screen.findByText('training of old')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'See its results' }));
    expect(await screen.findByRole('link', { name: 'dt' })).toBeInTheDocument();
    expect(where()).toContain('run=old');
  });

  it('a model opens in place and "Back to results" returns to the list as it was', async () => {
    const user = open('?step=results&sort=-Accuracy');
    await user.click(await screen.findByRole('link', { name: 'nb' }));
    expect(await screen.findByText('model page nb')).toBeInTheDocument();
    expect(where()).toContain(BASE);
    expect(await step('results')).toHaveAttribute('aria-current', 'page');
    await user.click(screen.getByRole('button', { name: 'Back to results' }));
    expect(await screen.findByRole('link', { name: 'nb' })).toBeInTheDocument();
    expect(where()).toContain('sort=-Accuracy');
  });

  it('opening the pipeline again returns to the step, run and view that were left', async () => {
    const user = open('?step=results&run=old&sort=-Accuracy');
    await screen.findByRole('link', { name: 'dt' });
    await user.click(screen.getByText('leave'));
    expect(await screen.findByText('another page')).toBeInTheDocument();
    await user.click(screen.getByText('open pipeline'));
    expect(await screen.findByRole('link', { name: 'dt' })).toBeInTheDocument();
    expect(where()).toBe(`${BASE}?step=results&run=old&sort=-Accuracy`);
  });

  it('a run that no longer exists gives way to the newest one', async () => {
    open('?step=results&run=gone');
    expect(await screen.findByRole('link', { name: 'lr' })).toBeInTheDocument();
  });

  it('nothing trained yet: Results and Deploy say so and lead to Train', async () => {
    api.runs.mockResolvedValue([]);
    const user = open('?step=results');
    const blocked = await screen.findByTestId('stage-blocked');
    expect(blocked).toHaveTextContent('There are no results yet');
    expect(await step('results')).toHaveTextContent('Train first');
    await user.click(within(blocked).getByRole('button', { name: 'Go to Train' }));
    expect(where()).toContain('step=train');
    await user.click(await step('deploy'));
    expect(await screen.findByTestId('stage-blocked')).toHaveTextContent('There is no model to deploy yet');
  });

  it('Deploy: any model, and the endpoints of this pipeline only, with URL and test box', async () => {
    const dep = (id: string, runId: string) => ({
      id,
      endpoint_slug: `slug-${id}`,
      run_id: runId,
      pipeline_id: 'pl',
      status: 'active',
      auth_mode: 'workspace',
      inference_count: 2,
      error_count: 0,
      created_at: '2026-11-03',
    });
    api.deployments.mockResolvedValue([dep('mine', 'new'), dep('theirs', 'other')]);
    const user = open('?step=results');
    await user.click(await screen.findByRole('button', { name: 'Deploy the best model' }));
    expect(await screen.findByText('deploy form new lr deploy')).toBeInTheDocument();
    expect(await screen.findByText('slug-mine')).toBeInTheDocument();
    expect(screen.queryByText('slug-theirs')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'URL and test' }));
    expect(screen.getByText('url of slug-mine')).toBeInTheDocument();
    expect(screen.getByText('test box')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open its page' })).toHaveAttribute('href', '/deployments/mine');
  });

  it('old links to a part still open it', async () => {
    open('?stage=review');
    expect(await screen.findByRole('heading', { level: 2, name: 'Train' })).toBeInTheDocument();
  });
});
