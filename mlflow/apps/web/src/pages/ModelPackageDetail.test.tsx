import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { modelPackage, trainingEnvironment, trainingJob } from '@/pages/__fixtures__/training';
import { ModelPackageDetail } from './ModelPackageDetail';

const getMock = vi.fn();
const serveMock = vi.fn();
const predictMock = vi.fn();
const batchMock = vi.fn();
const batchesMock = vi.fn();
const downloadMock = vi.fn();
const serverModelMock = vi.fn();
const jobMock = vi.fn();
const removeMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  modelPackagesApi: {
    get: (id: string) => getMock(id),
    serve: (id: string, body: unknown) => serveMock(id, body),
    stop: () => Promise.reject(new Error('not used')),
    remove: (id: string) => removeMock(id),
    predict: (id: string, rows: unknown) => predictMock(id, rows),
    batch: (id: string, body: unknown) => batchMock(id, body),
    batches: (id: string) => batchesMock(id),
    downloadBatch: (jobId: string, filename: string) => downloadMock(jobId, filename),
    serverModel: (id: string, body: unknown) => serverModelMock(id, body),
  },
  trainingJobsApi: { get: (id: string) => jobMock(id) },
  trainingEnvironmentsApi: {
    list: () => Promise.resolve([trainingEnvironment({ id: 'env-7', name: 'torch-gpu', version: 3 })]),
  },
}));
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
  computeAgentsApi: {
    list: () =>
      Promise.resolve([
        { id: 'a1', name: 'GPU box', status: 'online' },
        { id: 'a2', name: 'Old laptop', status: 'offline' },
      ]),
  },
  dataSourcesApi: { list: () => Promise.resolve([{ id: 'd1', name: 'Customers March' }]) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'editor', isLoading: false, isAdmin: false, canWrite: true }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/model-packages/pkg-1']}>
        <Routes>
          <Route path="/workspaces/:wsId/model-packages/:packageId" element={children} />
          <Route path="/workspaces/:wsId/model-packages" element={<p>Package list</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  for (const m of [getMock, serveMock, predictMock, batchMock, batchesMock, downloadMock, serverModelMock, jobMock, removeMock]) {
    m.mockReset();
  }
  batchesMock.mockResolvedValue([
    { job_id: 'b1abcdef99', status: 'succeeded', rows: 10, created_at: '2026-12-02T10:00:00Z', finished_at: null, error: null },
  ]);
  downloadMock.mockResolvedValue(undefined);
});

describe('<ModelPackageDetail>', () => {
  it('shows the signature, files and registry version, and predicts, scores and downloads', async () => {
    getMock.mockResolvedValue(modelPackage());
    predictMock.mockResolvedValue({ predictions: [0.87], agent_id: 'a1', latency_ms: 12 });
    batchMock.mockResolvedValue({ job_id: 'b2', status: 'queued' });
    serverModelMock.mockResolvedValue({ id: 'pipe-1', name: 'churn', version: 1 });
    const user = userEvent.setup();
    render(<ModelPackageDetail />, { wrapper });

    expect(await screen.findByRole('heading', { level: 1, name: 'churn' })).toBeInTheDocument();
    expect(screen.getByText('age')).toBeInTheDocument();
    expect(screen.getByText('score')).toBeInTheDocument();
    expect(screen.getByText('[-1, 1]')).toBeInTheDocument();
    expect(screen.getByText('model.onnx')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Version 2' })).toHaveAttribute('href', '/workspaces/ws-1/models/m1');
    expect(screen.getByText('On GPU box')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop serving' })).toBeInTheDocument();

    const rows = screen.getByLabelText('Rows (JSON)');
    expect(JSON.parse((rows as HTMLTextAreaElement).value)).toEqual([{ age: 0 }]);
    await user.click(screen.getByRole('button', { name: 'Predict' }));
    await waitFor(() => expect(predictMock).toHaveBeenCalledWith('pkg-1', [{ age: 0 }]));
    expect(await screen.findByText(/12 ms/)).toBeInTheDocument();
    expect(screen.getByText(/0\.87/)).toBeInTheDocument();

    await user.selectOptions(await screen.findByLabelText('Data source'), 'd1');
    await user.click(screen.getByRole('button', { name: 'Score' }));
    await waitFor(() => expect(batchMock).toHaveBeenCalledWith('pkg-1', { input: { kind: 'data_source', id: 'd1' } }));
    expect(await screen.findByText('Scoring started.')).toBeInTheDocument();

    await user.click(await screen.findByRole('button', { name: 'Download CSV' }));
    await waitFor(() => expect(downloadMock).toHaveBeenCalledWith('b1abcdef99', 'churn-scores-b1abcdef.csv'));

    await user.click(screen.getByRole('button', { name: 'Make a server model' }));
    await waitFor(() => expect(serverModelMock).toHaveBeenCalledWith('pkg-1', { name: 'churn' }));
    expect(await screen.findByText(/Saved as churn v1\./)).toBeInTheDocument();
  });

  it('serves on a picked machine with the GPU, links its training job and waits to predict', async () => {
    const off = modelPackage({
      flavor: 'pytorch',
      origin: 'training_job',
      training_job_id: 'j1',
      registered_model_id: null,
      serving: { status: 'off', agent_id: null, agent_name: null, gpu: false, job_id: null, error: null },
    });
    getMock.mockResolvedValue(off);
    jobMock.mockResolvedValue(trainingJob({ id: 'j1', project_id: 'p7' }));
    serveMock.mockResolvedValue({ ...off, serving: { ...off.serving, status: 'starting', agent_id: 'a1', agent_name: 'GPU box', gpu: true } });
    const user = userEvent.setup();
    render(<ModelPackageDetail />, { wrapper });

    expect(await screen.findByRole('link', { name: 'Open the training job' })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/projects/p7/training-jobs/j1',
    );
    expect(screen.getByText('Not in the registry.')).toBeInTheDocument();
    expect(screen.queryByText('Serve it from the server')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Predict' })).toBeDisabled();
    expect(screen.getByText('Start serving the model first.')).toBeInTheDocument();

    await screen.findByRole('option', { name: 'GPU box' });
    expect(screen.queryByRole('option', { name: 'Old laptop' })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Machine'), 'a1');
    await user.click(screen.getByRole('switch', { name: 'Use the GPU' }));
    await user.click(screen.getByRole('button', { name: 'Start serving' }));
    await waitFor(() => expect(serveMock).toHaveBeenCalledWith('pkg-1', { agent_id: 'a1', gpu: true }));
    expect(await screen.findByText('On GPU box · with GPU')).toBeInTheDocument();
  });

  it('serves in a picked environment', async () => {
    const off = modelPackage({
      serving: { status: 'off', agent_id: null, agent_name: null, gpu: false, job_id: null, error: null },
    });
    getMock.mockResolvedValue(off);
    serveMock.mockResolvedValue(off);
    const user = userEvent.setup();
    render(<ModelPackageDetail />, { wrapper });
    await screen.findByRole('option', { name: /torch-gpu v3/ });
    await user.selectOptions(screen.getByLabelText('Environment'), 'env-7');
    await user.click(screen.getByRole('button', { name: 'Start serving' }));
    await waitFor(() =>
      expect(serveMock).toHaveBeenCalledWith('pkg-1', expect.objectContaining({ environment_id: 'env-7' })),
    );
  });

  it('deletes the package after confirming and goes back to the list', async () => {
    getMock.mockResolvedValue(modelPackage());
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ModelPackageDetail />, { wrapper });

    await user.click(await screen.findByRole('button', { name: 'Delete package' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('This cannot be undone.');
    const buttons = screen.getAllByRole('button', { name: 'Delete package' });
    await user.click(buttons[buttons.length - 1]);
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('pkg-1'));
    expect(await screen.findByText('Package list')).toBeInTheDocument();
  });
});
