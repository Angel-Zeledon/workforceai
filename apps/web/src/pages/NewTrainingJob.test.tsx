import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingEnvironment, trainingJob } from '@/pages/__fixtures__/training';
import { NewTrainingJob } from './NewTrainingJob';

const createMock = vi.fn();
const uploadMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingEnvironmentsApi: {
    list: () => Promise.resolve([trainingEnvironment({ id: 'env-1', name: 'torch-gpu', version: 2, gpu: true })]),
  },
  trainingCodeApi: { upload: (ws: string, file: File) => uploadMock(ws, file) },
  trainingJobsApi: { create: (ws: string, body: unknown) => createMock(ws, body) },
}));
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
  gitApi: {
    list: () =>
      Promise.resolve([{ id: 'r1', url: 'https://github.com/acme/vision.git', default_branch: 'main' }]),
  },
  dataSourcesApi: { list: () => Promise.resolve([{ id: 'd1', name: 'Train images.csv' }]) },
  datasetsApi: { list: () => Promise.resolve([{ id: 'ds-3', version: 3 }]) },
  connectionsApi: { list: () => Promise.resolve([{ id: 'c1', name: 'warehouse' }]) },
  computeAgentsApi: {
    list: () => Promise.resolve([{ id: 'a1', name: 'GPU box', status: 'online' }]),
  },
  computePoolsApi: {
    overview: () =>
      Promise.resolve({
        clusters: [],
        pools: [{ id: 'pool-1', name: 'gpu-spot', enabled: true, purposes: ['training'], spot: true }],
        limits: {},
        server: {},
      }),
  },
}));

function renderForm() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/projects/p1/training-jobs/new']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/new" element={<NewTrainingJob />} />
          <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/:jobId" element={<p>job page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  createMock.mockReset();
  uploadMock.mockReset();
  createMock.mockResolvedValue(trainingJob({ id: 'j9' }));
});

describe('<NewTrainingJob>', () => {
  it('marks the missing fields and sends nothing', async () => {
    const user = userEvent.setup();
    renderForm();
    await screen.findByRole('option', { name: 'https://github.com/acme/vision.git' });
    await user.click(screen.getByRole('button', { name: 'Start training job' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Check the fields marked in red.');
    expect(screen.getAllByText('Fill this in.').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Pick a repository.')).toBeInTheDocument();
    expect(createMock).not.toHaveBeenCalled();
  });

  it('sends a Git job with data, settings, resources and torchrun', async () => {
    const user = userEvent.setup();
    const { container } = renderForm();
    await screen.findByRole('option', { name: 'https://github.com/acme/vision.git' });
    await screen.findByRole('option', { name: /torch-gpu v2/ });
    await user.type(screen.getByLabelText('Name'), 'resnet');
    await user.selectOptions(screen.getByLabelText('Repository'), 'r1');
    expect(screen.getByLabelText('Branch, tag or commit')).toHaveValue('main');
    await user.type(screen.getByLabelText('Command'), 'python train.py');
    await user.selectOptions(screen.getByLabelText('Environment'), 'env-1');

    await user.click(screen.getByRole('button', { name: 'Add data' }));
    await user.selectOptions(screen.getByLabelText('Data source'), 'd1');
    expect(screen.getByLabelText('File name')).toHaveValue('train_images');
    await screen.findByRole('option', { name: 'Version 3' });
    await user.selectOptions(screen.getByLabelText('Version'), 'ds-3');

    const hp = screen.getByRole('group', { name: /^Hyperparameters/ });
    await user.click(within(hp).getByRole('button', { name: 'Add a row' }));
    await user.type(container.querySelector('#hp-key-0') as HTMLInputElement, 'lr');
    await user.type(container.querySelector('#hp-value-0') as HTMLInputElement, '0.01');
    const env = screen.getByRole('group', { name: /^Environment variables/ });
    await user.click(within(env).getByRole('button', { name: 'Add a row' }));
    await user.type(container.querySelector('#env-key-0') as HTMLInputElement, 'MODE');
    await user.type(container.querySelector('#env-value-0') as HTMLInputElement, 'fast');
    await user.click(await screen.findByRole('checkbox', { name: 'warehouse' }));

    await user.clear(screen.getByLabelText('GPUs per machine'));
    await user.type(screen.getByLabelText('GPUs per machine'), '2');
    await user.click(screen.getByRole('radio', { name: 'Several GPUs or machines (torchrun)' }));
    await user.clear(screen.getByLabelText('Machines'));
    await user.type(screen.getByLabelText('Machines'), '2');
    await user.clear(screen.getByLabelText('Processes per machine'));
    await user.type(screen.getByLabelText('Processes per machine'), '4');
    await user.click(await screen.findByRole('checkbox', { name: /GPU box/ }));
    await user.type(screen.getByLabelText('Save the model as (optional)'), 'net');

    await user.click(screen.getByRole('button', { name: 'Start training job' }));
    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1));
    expect(createMock).toHaveBeenCalledWith('ws-1', {
      project_id: 'p1',
      name: 'resnet',
      source: { kind: 'git', repository_id: 'r1', ref: 'main', subdir: null },
      command: 'python train.py',
      environment_id: 'env-1',
      inputs: [{ name: 'train_images', kind: 'dataset', id: 'ds-3' }],
      hyperparameters: { lr: 0.01 },
      env: { MODE: 'fast' },
      connection_ids: ['c1'],
      resources: { cpu: null, memory_gb: null, gpu_count: 2, gpu_type: null },
      distribution: { kind: 'torchrun', nodes: 2, processes_per_node: 4 },
      agent_ids: ['a1'],
      max_retries: 0,
      timeout_minutes: 240,
      register: { name: 'net' },
    });
    expect(uploadMock).not.toHaveBeenCalled();
    expect(await screen.findByText('job page')).toBeInTheDocument();
  }, 30_000); // a long form walk-through: slow when the whole suite runs in parallel

  it('sends the compute pool, spot use and checkpoints instead of agents', async () => {
    uploadMock.mockResolvedValue({ id: 'bundle-2', filename: 'code.zip' });
    const user = userEvent.setup();
    renderForm();
    await user.click(screen.getByRole('radio', { name: 'Upload a folder' }));
    await user.upload(screen.getByLabelText('Folder as .zip or .tar.gz'), new File(['PK'], 'code.zip'));
    await user.type(screen.getByLabelText('Name'), 'on-pool');
    await user.type(screen.getByLabelText('Command'), 'python main.py');
    await screen.findByRole('option', { name: 'gpu-spot' });
    await user.selectOptions(screen.getByLabelText('Compute pool'), 'pool-1');
    expect(screen.queryByRole('checkbox', { name: /GPU box/ })).not.toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Save checkpoints/ })).toBeChecked();
    await user.selectOptions(screen.getByLabelText(/Spot nodes/, { selector: 'select' }), 'prefer');
    await user.click(screen.getByRole('button', { name: 'Start training job' }));
    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1));
    const body = createMock.mock.calls[0]![1];
    expect(body.compute).toEqual({ pool_id: 'pool-1', spot: 'prefer', checkpoint: { enabled: true } });
    expect(body.agent_ids).toBeUndefined();
  });

  it('uploads the folder first, then starts the job with its bundle', async () => {
    uploadMock.mockResolvedValue({ id: 'bundle-1', filename: 'code.zip' });
    const user = userEvent.setup();
    renderForm();
    await user.click(screen.getByRole('radio', { name: 'Upload a folder' }));
    const file = new File(['PK'], 'code.zip', { type: 'application/zip' });
    await user.upload(screen.getByLabelText('Folder as .zip or .tar.gz'), file);
    await user.type(screen.getByLabelText('Name'), 'from-zip');
    await user.type(screen.getByLabelText('Command'), 'python main.py');
    await user.click(screen.getByRole('button', { name: 'Start training job' }));
    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1));
    expect(uploadMock).toHaveBeenCalledWith('ws-1', file);
    expect(createMock.mock.calls[0]![1]).toMatchObject({
      name: 'from-zip',
      source: { kind: 'upload', bundle_id: 'bundle-1', subdir: null },
      command: 'python main.py',
    });
  });
});
