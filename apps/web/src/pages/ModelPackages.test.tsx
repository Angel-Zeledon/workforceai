import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { modelPackage } from '@/pages/__fixtures__/training';
import { ModelPackages } from './ModelPackages';

const listMock = vi.fn();
const importMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  modelPackagesApi: {
    list: (ws: string) => listMock(ws),
    import: (ws: string, file: File, params: unknown) => importMock(ws, file, params),
  },
}));
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'editor', isLoading: false, isAdmin: false, canWrite: true }),
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/model-packages']}>
        <Routes>
          <Route path="/workspaces/:wsId/model-packages" element={children} />
          <Route path="/workspaces/:wsId/model-packages/:packageId" element={<p>package page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  listMock.mockReset();
  importMock.mockReset();
});

describe('<ModelPackages>', () => {
  it('lists packages with framework, origin and serving status', async () => {
    listMock.mockResolvedValue([
      modelPackage(),
      modelPackage({
        id: 'pkg-2',
        name: 'resnet',
        flavor: 'pytorch',
        origin: 'training_job',
        training_job_id: 'j1',
        serving: { status: 'off', agent_id: null, agent_name: null, gpu: false, job_id: null, error: null },
      }),
    ]);
    render(<ModelPackages />, { wrapper });
    expect(await screen.findByRole('link', { name: 'churn' })).toHaveAttribute('href', '/workspaces/ws-1/model-packages/pkg-1');
    const table = screen.getByRole('region', { name: 'Model packages' });
    expect(within(table).getByText('ONNX')).toBeInTheDocument();
    expect(within(table).getByText('PyTorch')).toBeInTheDocument();
    expect(within(table).getByText('Imported')).toBeInTheDocument();
    expect(within(table).getByText('Training job')).toBeInTheDocument();
    expect(within(table).getByText('Serving')).toBeInTheDocument();
    expect(within(table).getByText('Not serving')).toBeInTheDocument();
    expect(within(table).getAllByText('2.00 KB')).toHaveLength(2);
  });

  it('imports a model file as the raw body with its settings in the query', async () => {
    listMock.mockResolvedValue([]);
    importMock.mockResolvedValue(modelPackage({ id: 'pkg-9' }));
    const user = userEvent.setup();
    render(<ModelPackages />, { wrapper });
    expect(await screen.findByText('No model packages yet')).toBeInTheDocument();
    await user.click(screen.getAllByRole('button', { name: 'Import a model' })[0]!);
    const dialog = await screen.findByRole('dialog');

    await user.click(within(dialog).getByRole('button', { name: 'Import' }));
    expect(within(dialog).getByText('Pick the model file.')).toBeInTheDocument();
    expect(importMock).not.toHaveBeenCalled();

    const file = new File(['onnx-bytes'], 'churn.onnx', { type: 'application/octet-stream' });
    await user.upload(within(dialog).getByLabelText('Model file'), file);
    expect(within(dialog).getByLabelText('Name')).toHaveValue('churn');
    expect(within(dialog).getByLabelText('Framework')).toHaveValue('onnx');

    const signature = within(dialog).getByLabelText('Inputs and outputs (JSON, optional)');
    await user.click(signature);
    await user.paste('{"inputs": [{"name": "age"}]}');
    await user.click(within(dialog).getByRole('button', { name: 'Import' }));
    expect(within(dialog).getByText('This is not JSON with inputs and outputs lists.')).toBeInTheDocument();

    await user.clear(signature);
    await user.click(signature);
    await user.paste('{"inputs": [{"name": "age", "type": "double"}]}');
    await user.click(within(dialog).getByRole('checkbox', { name: 'Prefers a GPU when serving' }));
    await user.click(within(dialog).getByRole('checkbox', { name: 'Also save it in the registry' }));
    await user.click(within(dialog).getByRole('button', { name: 'Import' }));

    await waitFor(() => expect(importMock).toHaveBeenCalledTimes(1));
    expect(importMock).toHaveBeenCalledWith('ws-1', file, {
      name: 'churn',
      flavor: 'onnx',
      filename: 'churn.onnx',
      register: false,
      signature: '{"inputs":[{"name":"age","type":"double"}]}',
      gpu: true,
    });
    expect(await screen.findByText('package page')).toBeInTheDocument();
  });
});
