import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingJob } from '@/pages/__fixtures__/training';
import { TrainingJobDetail } from './TrainingJobDetail';

const getMock = vi.fn();
const cancelMock = vi.fn();
const retryMock = vi.fn();
const logsMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingJobsApi: {
    get: (id: string) => getMock(id),
    cancel: (id: string) => cancelMock(id),
    retry: (id: string) => retryMock(id),
    logs: (id: string, after: number) => logsMock(id, after),
  },
}));
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'editor', isLoading: false, isAdmin: false, canWrite: true }),
}));

const BASE = '/workspaces/ws-1/projects/p1/training-jobs';

function renderAt(jobId: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`${BASE}/${jobId}`]}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/:jobId" element={<TrainingJobDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const m of [getMock, cancelMock, retryMock, logsMock]) m.mockReset();
  logsMock.mockResolvedValue({ lines: [{ seq: 1, node: 0, stream: 'stdout', text: 'step 10', at: '' }], next: 1, done: true });
});

describe('<TrainingJobDetail>', () => {
  it('shows the machines, the logs and links to the run, the package and the registry', async () => {
    getMock.mockResolvedValue(
      trainingJob({
        status: 'running',
        tracking_run_id: 'run-1',
        package_id: 'pkg-1',
        registered_model_id: 'm1',
        registered_model_version: 3,
        distribution: { kind: 'torchrun', nodes: 2, processes_per_node: 4, master_port: 29500 },
        nodes: [
          { rank: 0, job_id: 'n0', agent_id: 'a1', agent_name: 'gpu-box-1', status: 'running', started_at: null, finished_at: null, exit_code: null },
          { rank: 1, job_id: 'n1', agent_id: 'a2', agent_name: 'gpu-box-2', status: 'failed', started_at: null, finished_at: null, exit_code: 137 },
        ],
      }),
    );
    renderAt('j1');
    expect(await screen.findByRole('heading', { level: 1, name: 'resnet-finetune' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Metrics and files' })).toHaveAttribute('href', '/runs/run-1');
    expect(screen.getByRole('link', { name: 'Model package' })).toHaveAttribute('href', '/workspaces/ws-1/model-packages/pkg-1');
    expect(screen.getByRole('link', { name: 'Saved model, version 3' })).toHaveAttribute('href', '/workspaces/ws-1/models/m1');
    const machines = screen.getByRole('table');
    expect(within(machines).getByText('gpu-box-1')).toBeInTheDocument();
    expect(within(machines).getByText('gpu-box-2')).toBeInTheDocument();
    expect(within(machines).getByText('137')).toBeInTheDocument();
    expect(screen.getByText('2 machines × 4 processes')).toBeInTheDocument();
    expect(await screen.findByText('step 10')).toBeInTheDocument();
    expect(logsMock).toHaveBeenCalledWith('j1', 0);
    // A running job can be cancelled, not run again.
    expect(screen.queryByRole('button', { name: 'Run again' })).not.toBeInTheDocument();
  });

  it('cancels after confirming', async () => {
    getMock.mockResolvedValue(trainingJob({ status: 'queued' }));
    cancelMock.mockResolvedValue(trainingJob({ status: 'cancelled' }));
    const user = userEvent.setup();
    renderAt('j1');
    await user.click(await screen.findByRole('button', { name: 'Cancel job' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Every machine running it stops now.');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel job' }));
    await waitFor(() => expect(cancelMock).toHaveBeenCalledWith('j1'));
    expect(await screen.findByText('cancelled')).toBeInTheDocument();
  });

  it('explains a failure and runs the job again as a new one', async () => {
    getMock.mockImplementation((id: string) =>
      Promise.resolve(
        id === 'j1'
          ? trainingJob({ status: 'failed', error_code: 'not_a_known_code', error: 'CUDA out of memory' })
          : trainingJob({ id: 'j2', name: 'resnet-finetune (2)', status: 'queued', retry_of: 'j1' }),
      ),
    );
    retryMock.mockResolvedValue(trainingJob({ id: 'j2', status: 'queued', retry_of: 'j1' }));
    const user = userEvent.setup();
    renderAt('j1');
    expect(await screen.findByText('Why it failed')).toBeInTheDocument();
    expect(screen.getByText('CUDA out of memory')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cancel job' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Run again' }));
    await waitFor(() => expect(retryMock).toHaveBeenCalledWith('j1'));
    expect(await screen.findByRole('heading', { level: 1, name: 'resnet-finetune (2)' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Rerun of an earlier job' })).toHaveAttribute('href', `${BASE}/j1`);
  });
});
