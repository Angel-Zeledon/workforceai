/**
 * The merged run page: URL tabs (Leaderboard / Compare / Log / Comments /
 * Forecast), the default tab per run state, the spec 2.4 header and the old
 * sibling URLs that now land on a tab.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  trials: vi.fn(),
  trial: vi.fn(),
  trialPlot: vi.fn(),
  cancel: vi.fn(),
  execute: vi.fn(),
  ensembleOptions: vi.fn(),
  plotForRun: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: api.get,
    trials: api.trials,
    trial: api.trial,
    trialPlot: api.trialPlot,
    cancel: api.cancel,
    ensembleOptions: api.ensembleOptions,
    trialDownload: vi.fn(),
    createEnsemble: vi.fn(),
  },
  experimentsApi: {
    get: () => Promise.resolve({ id: 'e1', name: 'pipeline-studio:Juice', task: 'classification', target: 'y' }),
  },
  pipelineSpecsApi: {
    get: () => Promise.resolve({ id: 'spec1', name: 'Pipeline A', model_selection: { mode: 'compare' } }),
    execute: api.execute,
  },
  pipelineStepsApi: { catalog: () => Promise.resolve([]) },
  dataSourcesApi: { get: () => Promise.resolve({ id: 'ds1', name: 'titanic.csv' }) },
  datasetsApi: {
    list: () =>
      Promise.resolve([
        { id: 'd1', version: 1, created_at: '2026-10-01' },
        { id: 'd2', version: 2, created_at: '2026-10-20' },
        { id: 'd3', version: 3, created_at: '2026-11-20' },
      ]),
  },
  describeApi: { models: () => Promise.resolve([]), metrics: () => Promise.resolve([]) },
  plotsApi: { forRun: api.plotForRun },
  pipelinesApi: { list: () => Promise.resolve([]) },
  workspacesApi: { get: () => Promise.resolve({ id: 'w1', name: 'Studio demo' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Juice demo', tags: [] }) },
  projectMembersApi: { access: () => Promise.resolve({ can_edit: true, can_manage: true }) },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
// Heavy children with their own tests.
vi.mock('@/components/WorkerLoadCard', () => ({ WorkerLoadCard: () => <div>worker-load</div> }));
vi.mock('@/components/TrainingChart', () => ({ TrainingChart: () => <div>training-chart</div> }));
vi.mock('@/components/RunRunningCard', () => ({ RunRunningCard: () => <div>running-card</div> }));
vi.mock('@/components/FailureDebuggerCard', () => ({ FailureDebuggerCard: () => <div>failure-debugger</div> }));
vi.mock('@/components/RunExplainerCard', () => ({ RunExplainerCard: () => <div>run-explainer</div> }));
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => <div>comments-panel</div> }));
vi.mock('@/components/EventLogDrawer', () => ({
  EventLogDrawer: ({ open }: { open: boolean }) => (open ? <div>event-drawer</div> : null),
}));
vi.mock('@/components/deploy/DeployExportPanel', () => ({ DeployExportPanel: () => <div>deploy-export</div> }));
vi.mock('@/components/PipelineDiagram', () => ({ PipelineDiagram: () => <div>pipeline-diagram</div> }));
vi.mock('@/components/PlotlyFigure', () => ({
  PlotlyFigure: ({ title }: { title?: string }) => <div>plot:{title}</div>,
}));

import { RunDetail, RunPage } from './RunDetail';

const RUN = {
  id: 'r1abcdef',
  experiment_id: 'e1',
  project_id: 'p1',
  workspace_id: 'w1',
  status: 'succeeded',
  started_at: '2026-11-01T10:00:00Z',
  finished_at: '2026-11-01T10:05:00Z',
  created_at: '2026-11-01T10:00:00Z',
  duration_ms: 300_000,
  error: null,
  snapshot: { task: 'classification', fold: 5 },
  pipeline_spec_id: 'spec1',
  pipeline_spec_version: 3,
};

const trial = (id: string, accuracy: number, over: Record<string, unknown> = {}) => ({
  id,
  run_id: 'r1abcdef',
  model_id: id,
  name: id,
  rank: null,
  metrics: { Accuracy: accuracy },
  is_best: false,
  status: 'succeeded',
  duration_ms: 1500,
  error: null,
  has_artifact: true,
  size_bytes: 2048,
  kind: 'compare',
  ...over,
});

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{`${loc.pathname}${loc.search}`}</div>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/runs/:runId" element={<RunPage />} />
          <Route
            path="/workspaces/:ws/projects/:p/pipeline-studio/:specId"
            element={<div>studio-page</div>}
          />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const tabNames = () => screen.getAllByRole('tab').map((t) => t.textContent);
const selectedTab = () => screen.getAllByRole('tab').find((t) => t.getAttribute('aria-selected') === 'true');

beforeEach(() => {
  vi.clearAllMocks();
  api.get.mockResolvedValue(RUN);
  api.trials.mockResolvedValue({
    run_id: 'r1abcdef',
    items: [trial('lr', 0.95), trial('ridge', 0.9), trial('nb', 0.8)],
  });
  api.ensembleOptions.mockResolvedValue({
    supported: true,
    reason: null,
    task: 'classification',
    min_members: 2,
    max_members: 10,
    blend_methods: [],
    meta_learners: [],
    trials: ['lr', 'ridge', 'nb'].map((id) => ({ id, eligible: true, reason: null, supports_proba: true })),
  });
  api.trial.mockImplementation((_run: string, id: string) =>
    Promise.resolve({
      id,
      model_id: id,
      task: 'classification',
      rank: id === 'lr' ? 1 : 2,
      is_best: id === 'lr',
      metrics: { Accuracy: id === 'lr' ? 0.95 : 0.9 },
      pipeline_tree: null,
    }),
  );
  api.trialPlot.mockResolvedValue({ figure: { data: [], layout: {} } });
  api.plotForRun.mockResolvedValue({ figure: { data: [], layout: {} } });
});

describe('<RunDetail> header', () => {
  it('titles the run by pipeline and date, shows status, a meta line linking the pipeline, and Deploy best model as primary', async () => {
    renderAt('/runs/r1abcdef');
    expect(
      await screen.findByRole('heading', { level: 1, name: /^Pipeline A · / }, { timeout: 10000 }),
    ).toBeInTheDocument();
    expect(await screen.findByText('succeeded', {}, { timeout: 10000 })).toBeInTheDocument();
    const source = await screen.findByRole('link', { name: 'Pipeline A v3' }, { timeout: 10000 });
    expect(source).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/pipeline-studio/spec1?step=results&run=r1abcdef',
    );
    expect(await screen.findByText('3 models', {}, { timeout: 10000 })).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', { name: /deploy best model/i }, { timeout: 10000 }));
    const dialog = await screen.findByRole('dialog', {}, { timeout: 10000 });
    expect(await within(dialog).findByText('deploy-export', {}, { timeout: 10000 })).toBeInTheDocument();
  }, 30000);

  it('Train again is a secondary link to the pipeline spec', async () => {
    renderAt('/runs/r1abcdef');
    await userEvent.click(await screen.findByRole('link', { name: /train again/i }));
    expect(await screen.findByText('studio-page')).toBeInTheDocument();
  });

  it('hides Train again when the run has no pipeline spec', async () => {
    api.get.mockResolvedValue({ ...RUN, pipeline_spec_id: null });
    renderAt('/runs/r1abcdef');
    await screen.findByRole('button', { name: /deploy best model/i });
    expect(screen.queryByRole('link', { name: /train again/i })).not.toBeInTheDocument();
  });

  it('cancel run asks first and is only enabled while the run is pending', async () => {
    api.get.mockResolvedValue({ ...RUN, status: 'running', finished_at: null, duration_ms: null });
    api.cancel.mockResolvedValue({});
    renderAt('/runs/r1abcdef');
    await screen.findByText('running');
    // No primary while training; the event log is the secondary action.
    expect(screen.queryByRole('button', { name: /deploy best model/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Cancel run' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel run' }));
    await waitFor(() => expect(api.cancel).toHaveBeenCalledWith('r1abcdef'));
  });

  it('does not list Cancel run once the run has finished', async () => {
    renderAt('/runs/r1abcdef');
    await screen.findByRole('button', { name: /deploy best model/i });
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }));
    expect(screen.getByRole('menuitem', { name: 'Model card' })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Cancel run' })).not.toBeInTheDocument();
  });

  it('failed runs offer Train again as the primary action', async () => {
    api.get.mockResolvedValue({ ...RUN, status: 'failed', error: 'ValueError: boom' });
    renderAt('/runs/r1abcdef');
    expect(await screen.findByText('ValueError: boom')).toBeInTheDocument();
    expect(screen.getByText('failure-debugger')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /train again/i })).toHaveClass('bg-accent-600');
  });
});

describe('<RunDetail> tabs', () => {
  it('done: Leaderboard by default; no Forecast tab for a non-time-series run', async () => {
    renderAt('/runs/r1abcdef');
    expect(await screen.findByText('run-explainer')).toBeInTheDocument();
    expect(tabNames()).toEqual(['Leaderboard3', 'Compare', 'Changes', 'Charts', 'Training', 'Comments']);
    expect(selectedTab()).toHaveTextContent('Leaderboard');
    expect(await screen.findByRole('table')).toBeInTheDocument();
  });

  it('running: Log by default, with live progress and the snapshot; the drawer auto-opens', async () => {
    api.get.mockResolvedValue({ ...RUN, status: 'running', finished_at: null, duration_ms: null });
    renderAt('/runs/r1abcdef');
    expect(await screen.findByText('running-card')).toBeInTheDocument();
    expect(selectedTab()).toHaveTextContent('Training');
    expect(screen.getByText('worker-load')).toBeInTheDocument();
    expect(screen.getByText('fold')).toBeInTheDocument();
    expect(screen.getByText('event-drawer')).toBeInTheDocument();
  });

  it('switches tabs through ?tab= (Comments) and keeps the run page', async () => {
    renderAt('/runs/r1abcdef');
    await userEvent.click(await screen.findByRole('tab', { name: 'Comments' }));
    expect(screen.getByText('comments-panel')).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/runs/r1abcdef?tab=comments');
  });

  it('Training of a finished run shows how it was trained and starts it again with the same settings', async () => {
    api.get.mockResolvedValue({
      ...RUN,
      snapshot: {
        task: 'classification',
        target: 'Survived',
        data_source_id: 'ds1',
        setup_params: { fold: 5, fold_strategy: 'kfold', session_id: 42 },
        pipeline_spec_steps: [
          { id: 's1', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true },
          { id: 's2', type: 'pca', columns: [], params: {}, enabled: false },
        ],
      },
    });
    api.execute.mockResolvedValue({ id: 'r2' });
    renderAt('/runs/r1abcdef?tab=log');
    const card = await screen.findByTestId('training-setup');
    expect(await within(card).findByRole('link', { name: 'titanic.csv' })).toHaveAttribute(
      'href',
      '/workspaces/w1/datasets/ds1/profile?project=p1',
    );
    expect(await within(card).findByText(/version 2/)).toBeInTheDocument();
    expect(card).toHaveTextContent('Survived');
    expect(card).toHaveTextContent('5 folds · K-fold');
    expect(card).toHaveTextContent('42');
    expect(card).toHaveTextContent('lr, ridge, nb');
    expect(card).toHaveTextContent(/1\..*age/);
    expect(card).not.toHaveTextContent('2.');
    expect(within(card).getByRole('link', { name: 'Open this pipeline version (v3)' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/pipeline-studio/spec1?step=columns',
    );
    await userEvent.click(within(card).getByRole('button', { name: 'Train again with these settings' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Train again with these settings' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/runs/r2?tab=log'));
    expect(api.execute).toHaveBeenCalledWith('spec1', expect.objectContaining({ data_source_id: 'ds1' }));
  });

  it('?log=1 opens the event log drawer and is stripped from the URL', async () => {
    renderAt('/runs/r1abcdef?log=1');
    expect(await screen.findByText('event-drawer')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/runs\/r1abcdef$/));
  });

  it('Compare: defaults to the two best models, switches with the pickers and shows diagnostics', async () => {
    renderAt('/runs/r1abcdef?tab=compare');
    expect(await screen.findByText('Rank #1 · Best')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Model A' })).toHaveValue('lr');
    expect(screen.getByRole('combobox', { name: 'Model B' })).toHaveValue('ridge');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Model B' }), 'nb');
    expect(screen.getByTestId('where')).toHaveTextContent('tab=compare&a=lr&b=nb');
    await userEvent.click(screen.getByRole('radio', { name: /pipeline structure/i }));
    expect(screen.getAllByText('pipeline-diagram')).toHaveLength(2);
    await userEvent.click(screen.getByRole('radio', { name: /diagnostics/i }));
    expect((await screen.findAllByText(/^plot:/)).length).toBeGreaterThan(0);
  });

  it('Compare: the same model on both sides says so instead of showing a zero-difference table', async () => {
    renderAt('/runs/r1abcdef?tab=compare&a=lr&b=lr');
    expect(await screen.findByText(/same model on both sides/i)).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: /winner/i })).not.toBeInTheDocument();
  });

  it('Compare needs two trained models', async () => {
    api.trials.mockResolvedValue({ run_id: 'r1abcdef', items: [trial('lr', 0.95)] });
    renderAt('/runs/r1abcdef?tab=compare');
    expect(await screen.findByText(/compare needs two trained models/i)).toBeInTheDocument();
  });

  it('Leaderboard picks of exactly two models open Compare', async () => {
    renderAt('/runs/r1abcdef');
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Select lr' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select nb' }));
    const bar = screen.getByRole('region', { name: /ensemble actions/i });
    await userEvent.click(within(bar).getByRole('button', { name: 'Compare' }));
    expect(screen.getByTestId('where')).toHaveTextContent('tab=compare&a=lr&b=nb');
    expect(selectedTab()).toHaveTextContent('Compare');
  });

  it('time-series runs get a Forecast tab with the workbench views', async () => {
    api.get.mockResolvedValue({ ...RUN, snapshot: { task: 'time_series' } });
    renderAt('/runs/r1abcdef?tab=forecast');
    expect(await screen.findByText('plot:Forecast vs. actual')).toBeInTheDocument();
    expect(tabNames()).toContain('Forecast');
    await userEvent.click(screen.getByRole('radio', { name: 'ACF / PACF' }));
    expect(await screen.findByText('plot:Partial autocorrelation')).toBeInTheDocument();
  });

  it('?tab=forecast on a non-time-series run falls back to the default tab', async () => {
    renderAt('/runs/r1abcdef?tab=forecast');
    expect(await screen.findByRole('table')).toBeInTheDocument();
    expect(selectedTab()).toHaveTextContent('Leaderboard');
  });
});

describe('/runs/:id: one home for a pipeline run', () => {
  function renderRoute(path: string) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/runs/:runId" element={<RunDetail />} />
            <Route
              path="/workspaces/:ws/projects/:p/pipeline-studio/:specId"
              element={<div>studio-page</div>}
            />
          </Routes>
          <Where />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it('sends a run of a pipeline to that pipeline’s Results, keeping the query', async () => {
    renderRoute('/runs/r1abcdef?tab=compare&a=t1&b=t2');
    expect(await screen.findByText('studio-page')).toBeInTheDocument();
    const where = screen.getByTestId('where').textContent;
    expect(where).toContain('/workspaces/w1/projects/p1/pipeline-studio/spec1');
    expect(where).toContain('step=results');
    expect(where).toContain('run=r1abcdef');
    expect(where).toContain('tab=compare');
    expect(where).toContain('a=t1');
  });

  it('turns the old ?log=1 into the training tab', async () => {
    renderRoute('/runs/r1abcdef?log=1');
    await screen.findByText('studio-page');
    const where = screen.getByTestId('where').textContent;
    expect(where).toContain('tab=log');
    expect(where).not.toContain('log=1');
  });

  it('keeps the run page for a run without a pipeline', async () => {
    api.get.mockResolvedValue({ ...RUN, pipeline_spec_id: null, pipeline_spec_version: null });
    renderRoute('/runs/r1abcdef');
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument();
    expect(screen.queryByText('studio-page')).not.toBeInTheDocument();
  });
});
