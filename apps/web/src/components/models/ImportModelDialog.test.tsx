import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ModelUpload, ModelUploadOptions } from '@/api/modelUploads';
import { ImportModelDialog } from './ImportModelDialog';

const optionsMock = vi.fn();
const createMock = vi.fn();
const checkMock = vi.fn();
const registerMock = vi.fn();
const deployMock = vi.fn();

vi.mock('@/api/modelUploads', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/modelUploads')>()),
  modelUploadsApi: {
    options: (ws: string) => optionsMock(ws),
    create: (...a: unknown[]) => createMock(...a),
    check: (...a: unknown[]) => checkMock(...a),
    register: (...a: unknown[]) => registerMock(...a),
  },
}));
vi.mock('@/api/endpoints', () => ({
  registryApi: { deploy: (...a: unknown[]) => deployMock(...a) },
}));

function options(over: Partial<ModelUploadOptions> = {}): ModelUploadOptions {
  return {
    formats: [],
    pickle_mode: 'sandbox',
    can_upload_executable: true,
    max_bytes: 200 * 1024 * 1024,
    max_sample_bytes: 5 * 1024 * 1024,
    per_day: 5,
    used_today: 1,
    ...over,
  };
}

function upload(over: Partial<ModelUpload> = {}): ModelUpload {
  return {
    id: 'up-1',
    workspace_id: 'ws-1',
    filename: 'churn.joblib',
    format: 'pickle',
    executable: true,
    size_bytes: 1234,
    sha256: 'a'.repeat(64),
    status: 'validated',
    error_code: null,
    has_sample: false,
    pipeline_id: null,
    registered_model_version_id: null,
    created_by: 'u1',
    created_at: null,
    report: {
      framework: 'sklearn',
      estimator: 'Pipeline:LogisticRegression',
      task: 'classification',
      columns: ['a', 'b'],
      classes: ['no', 'yes'],
      has_proba: true,
      onnx: { status: 'converted' },
      served_format: 'onnx',
      sample: { rows: 3, from_user: false, pred: ['no', 'yes'] },
      warnings: [
        { code: 'pickle_runs_code', params: {} },
        { code: 'version_mismatch', params: { library: 'sklearn', file: '1.5.2', installed: '1.7.2' } },
      ],
    },
    ...over,
  };
}

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

const file = (name: string) => new File(['x'], name, { type: 'application/octet-stream' });

beforeEach(() => {
  for (const m of [optionsMock, createMock, checkMock, registerMock, deployMock]) m.mockReset();
});

describe('<ImportModelDialog>', () => {
  it('warns that pickle files run code and checks, registers and deploys', async () => {
    optionsMock.mockResolvedValue(options());
    createMock.mockResolvedValue(upload());
    registerMock.mockResolvedValue({
      upload: upload({ status: 'registered' }),
      pipeline_id: 'p1',
      registered_model_id: 'rm1',
      registered_model_version_id: 'v1',
      version: 1,
    });
    deployMock.mockResolvedValue({ id: 'dep-1' });
    const user = userEvent.setup();
    render(<ImportModelDialog wsId="ws-1" open onClose={() => {}} />, { wrapper });

    expect(await screen.findByTestId('import-limits')).toHaveTextContent('1 of 5');
    await user.upload(screen.getByLabelText('Model file'), file('churn.joblib'));
    expect(screen.getByRole('alert')).toHaveTextContent('Pickle and joblib files run code');
    await user.click(screen.getByRole('button', { name: 'Check model' }));

    expect(await screen.findByText('Check passed')).toBeInTheDocument();
    expect(createMock).toHaveBeenCalledWith('ws-1', expect.any(File), null, {});
    expect(screen.getByTestId('served-as')).toHaveTextContent('Converted ONNX model');
    expect(screen.getByText('sklearn: file 1.5.2, installed 1.7.2')).toBeInTheDocument();
    // auto-filled from the check
    expect(screen.getByLabelText('Input columns (optional)')).toHaveValue('a, b');
    expect(screen.getByLabelText('Class labels (optional)')).toHaveValue('no, yes');
    expect(screen.getByLabelText('Model name')).toHaveValue('churn');
    // every concept carries a "?"
    for (const term of ['Format', 'Framework', 'Sandbox', 'ONNX conversion', 'Served as', 'Warnings']) {
      expect(screen.getAllByRole('button', { name: new RegExp(`About ${term}`, 'i') }).length).toBeGreaterThan(0);
    }

    await user.click(screen.getByRole('button', { name: 'Register model' }));
    expect(await screen.findByText(/Registered as version 1/)).toBeInTheDocument();
    expect(registerMock).toHaveBeenCalledWith(
      'up-1',
      expect.objectContaining({ name: 'churn', task: 'classification', columns: ['a', 'b'], classes: ['no', 'yes'] }),
    );
    expect(screen.getByLabelText('Endpoint name')).toHaveValue('churn');
    await user.click(screen.getByRole('button', { name: 'Deploy' }));
    await waitFor(() => expect(deployMock).toHaveBeenCalledWith('rm1', 'v1', { endpoint_slug: 'churn', auth_mode: 'workspace' }));
    expect(await screen.findByRole('link', { name: 'Open the deployment' })).toHaveAttribute('href', '/deployments/dep-1');
  });

  it('blocks pickles for members who may not upload them, but not ONNX', async () => {
    optionsMock.mockResolvedValue(options({ can_upload_executable: false }));
    const user = userEvent.setup();
    render(<ImportModelDialog wsId="ws-1" open onClose={() => {}} />, { wrapper });
    await screen.findByTestId('import-limits');
    await user.upload(screen.getByLabelText('Model file'), file('model.pkl'));
    expect(screen.getByRole('alert')).toHaveTextContent('Only workspace admins');
    expect(screen.getByRole('button', { name: 'Check model' })).toBeDisabled();

    await user.upload(screen.getByLabelText('Model file'), file('model.onnx'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check model' })).toBeEnabled();
  });

  it('shows the coded error of a refused file', async () => {
    optionsMock.mockResolvedValue(options());
    createMock.mockRejectedValue(new Error('The file tried to do something a model never needs'));
    const user = userEvent.setup();
    render(<ImportModelDialog wsId="ws-1" open onClose={() => {}} />, { wrapper });
    await screen.findByTestId('import-limits');
    await user.upload(screen.getByLabelText('Model file'), file('evil.onnx'));
    await user.click(screen.getByRole('button', { name: 'Check model' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('never needs');
  });
});
