import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Orchestration } from './Orchestration';
import { OrchestrationDetail } from './OrchestrationDetail';

const api = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  limits: vi.fn(),
  scheduler: vi.fn(),
  runs: vi.fn(),
  get: vi.fn(),
  version: vi.fn(),
  stepTypes: vi.fn(),
  validate: vi.fn(),
  saveVersion: vi.fn(),
  run: vi.fn(),
  getRun: vi.fn(),
  stepLogs: vi.fn(),
  triggers: vi.fn(),
  versions: vi.fn(),
  exportAs: vi.fn(),
  rerun: vi.fn(),
  cancelRun: vi.fn(),
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  orchestrationApi: api,
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'admin', isLoading: false, isAdmin: true, canWrite: true }),
}));

const SPEC = {
  name: 'churn',
  description: '',
  params: { data_source_id: { type: 'string', required: true } },
  steps: [
    { id: 'load', type: 'data_load', needs: [], params: {} },
    { id: 'train', type: 'train', needs: ['load'], params: {} },
  ],
};
const PIPE = {
  id: 'p1', workspace_id: 'w1', name: 'churn', description: 'weekly', enabled: true, current_version: 2,
  spec: SPEC, created_at: null,
};

function mount(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/workspaces/:wsId/orchestration" element={<Orchestration />} />
          <Route path="/workspaces/:wsId/orchestration/:pipelineId" element={<OrchestrationDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.limits.mockResolvedValue({
    pipelines: { used: 1, cap: 5 }, steps_per_pipeline: { cap: 20 }, runs_today: { used: 0, cap: 20 }, triggers: { used: 0, cap: 5 },
  });
  api.stepTypes.mockResolvedValue({ items: [{ type: 'data_load', label: 'Load data' }, { type: 'train', label: 'Train' }, { type: 'validate' }] });
  api.validate.mockResolvedValue({ valid: true, errors: [], yaml: 'name: churn\n' });
  api.runs.mockResolvedValue({ items: [] });
});

describe('<Orchestration> list', () => {
  it('lists pipelines with their last run and the limit line', async () => {
    api.list.mockResolvedValue({
      items: [{ ...PIPE, last_run_status: 'failed', last_run_at: '2026-12-01T10:00:00Z' }],
    });
    mount('/workspaces/w1/orchestration');
    expect(await screen.findByRole('link', { name: 'churn' })).toHaveAttribute('href', '/workspaces/w1/orchestration/p1');
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(await screen.findByText('1 of 5 pipelines used')).toBeInTheDocument();
  });

  it('creates a pipeline from the retrain template', async () => {
    api.list.mockResolvedValue({ items: [] });
    api.create.mockResolvedValue({ ...PIPE, id: 'new1' });
    api.get.mockResolvedValue(PIPE);
    mount('/workspaces/w1/orchestration');
    expect(await screen.findByText(/No pipelines yet/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Name'), 'weekly');
    await userEvent.click(screen.getByRole('button', { name: 'Create pipeline' }));
    await waitFor(() => expect(api.create).toHaveBeenCalled());
    const [ws, body] = api.create.mock.calls[0];
    expect(ws).toBe('w1');
    expect(body.name).toBe('weekly');
    expect(body.spec.steps.map((s: { id: string }) => s.id)).toEqual(['load', 'validate', 'train', 'gate', 'register']);
  });
});

describe('<OrchestrationDetail>', () => {
  it('shows the DAG, adds a step, shows the server validation and saves a version', async () => {
    api.get.mockResolvedValue(PIPE);
    api.validate.mockResolvedValue({
      valid: false,
      errors: [{ code: 'pipeline_bad_expression', step_id: 'train', params: { step_id: 'train', detail: 'oops' } }],
    });
    api.saveVersion.mockResolvedValue({ version: 3 });
    mount('/workspaces/w1/orchestration/p1');
    expect(await screen.findByRole('button', { name: 'Step load (data_load)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Step train (train)' })).toBeInTheDocument();
    expect(await screen.findByText(/expression that cannot be read: oops/)).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText('Step type'), 'validate');
    await userEvent.click(screen.getByRole('button', { name: 'Add step' }));
    expect(await screen.findByRole('button', { name: 'Step validate (validate)' })).toBeInTheDocument();
  });

  it('starts a run with the parameters and opens the run view', async () => {
    api.get.mockResolvedValue(PIPE);
    api.run.mockResolvedValue({ id: 'r1' });
    api.getRun.mockResolvedValue({
      id: 'r1', pipeline_id: 'p1', workspace_id: 'w1', version: 2, status: 'running', params: {}, trigger_kind: 'manual',
      trigger_ref: null, rerun_of: null, started_at: null, finished_at: null, created_at: null, error: null,
      steps: [
        { key: 'load', base_id: 'load', index: null, type: 'data_load', status: 'succeeded', attempt: 1, started_at: null, finished_at: null, duration_ms: 1200, cache_hit: false, output: { rows: 3 }, error: null, error_code: null, error_params: null, artifacts: [], depends_on: [] },
        { key: 'train', base_id: 'train', index: null, type: 'train', status: 'running', attempt: 1, started_at: null, finished_at: null, duration_ms: null, cache_hit: false, output: null, error: null, error_code: null, error_params: null, artifacts: [], depends_on: ['load'] },
      ],
    });
    api.stepLogs.mockResolvedValue({ logs: 'loading 3 rows' });
    mount('/workspaces/w1/orchestration/p1');
    await screen.findByRole('button', { name: 'Step load (data_load)' });
    await userEvent.click(screen.getByRole('button', { name: 'Run now' }));
    await userEvent.type(screen.getByLabelText(/data_source_id/), 'ds-9');
    await userEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('p1', { params: { data_source_id: 'ds-9' } }));
    const node = await screen.findByRole('button', { name: 'Step load (data_load)' });
    expect(node).toHaveAttribute('data-status', 'succeeded');
    expect(screen.getByRole('button', { name: 'Step train (train)' })).toHaveAttribute('data-status', 'running');
    await userEvent.click(node);
    expect(await screen.findByTestId('step-logs')).toHaveTextContent('loading 3 rows');
    expect(screen.getByRole('button', { name: 'Cancel run' })).toBeInTheDocument();
  });

  it('offers rerun from the failed step with its localized error', async () => {
    api.get.mockResolvedValue(PIPE);
    api.rerun.mockResolvedValue({ id: 'r2' });
    api.getRun.mockResolvedValue({
      id: 'r1', pipeline_id: 'p1', workspace_id: 'w1', version: 2, status: 'failed', params: {}, trigger_kind: 'schedule',
      trigger_ref: null, rerun_of: null, started_at: null, finished_at: null, created_at: null, error: null,
      steps: [
        { key: 'train', base_id: 'train', index: null, type: 'train', status: 'failed', attempt: 2, started_at: null, finished_at: null, duration_ms: 50, cache_hit: false, output: null, error: 'boom', error_code: 'pipeline_step_timeout', error_params: { step_id: 'train' }, artifacts: [], depends_on: [] },
      ],
    });
    api.stepLogs.mockResolvedValue({ logs: '' });
    mount('/workspaces/w1/orchestration/p1?run=r1');
    expect(await screen.findByRole('button', { name: 'Rerun from the failed step' })).toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'Step train (train)' }));
    expect(await screen.findByText("Step 'train' took longer than its time limit.")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Rerun from this step' })).toBeInTheDocument();
  });

  it('shows the export in the chosen format', async () => {
    api.get.mockResolvedValue(PIPE);
    api.exportAs.mockResolvedValue({ format: 'yaml', filename: 'churn.yaml', content: 'name: churn' });
    api.triggers.mockResolvedValue({ items: [] });
    mount('/workspaces/w1/orchestration/p1');
    await screen.findByRole('button', { name: 'Step load (data_load)' });
    await userEvent.click(screen.getByRole('tab', { name: 'Export' }));
    expect(await screen.findByTestId('export-content')).toHaveTextContent('name: churn');
    expect(screen.getAllByRole('radio')).toHaveLength(6);
  });
});
