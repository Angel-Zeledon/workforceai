import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { loggingExamples } from '@/components/tracking/loggingExamples';
import { TrackedRunPage } from './TrackedRunPage';

const get = vi.fn();
const metrics = vi.fn();
const registerModel = vi.fn();
const access = vi.fn();
const authConfig = vi.fn();
const artifacts = vi.fn();
const patchRun = vi.fn();
const registerLogged = vi.fn();
const modelArtifacts = vi.fn();
vi.mock('@/api/tracking', () => ({
  trackingV2Api: {
    artifacts: (...a: unknown[]) => artifacts(...a),
    patchRun: (...a: unknown[]) => patchRun(...a),
    registerModel: (...a: unknown[]) => registerLogged(...a),
    modelArtifacts: (...a: unknown[]) => modelArtifacts(...a),
    modelFileBlob: vi.fn(),
    preview: vi.fn(),
    filesUrl: vi.fn(),
    fileBlob: vi.fn(),
    rawBlob: vi.fn(),
    deleteFile: vi.fn(),
  },
}));
vi.mock('@/api/endpoints', () => ({
  trackingApi: {
    get: (...a: unknown[]) => get(...a),
    metrics: (...a: unknown[]) => metrics(...a),
    registerModel: (...a: unknown[]) => registerModel(...a),
    downloadFile: vi.fn(),
  },
  projectMembersApi: { access: (...a: unknown[]) => access(...a) },
  authApi: { config: (...a: unknown[]) => authConfig(...a) },
}));

const RUN = {
  id: 'run-1234567890',
  experiment_id: 'exp-1',
  experiment_name: 'tuning',
  project_id: 'p1',
  workspace_id: 'w1',
  name: 'baseline',
  status: 'succeeded',
  source: 'code',
  started_at: '2026-11-30T10:00:00Z',
  finished_at: '2026-11-30T10:01:00Z',
  duration_ms: 60000,
  created_by: 'u1',
  created_at: '2026-11-30T10:00:00Z',
  counts: { params: 2, tags: 1, metrics: 2, metric_points: 6, files: 2, file_bytes: 30 },
  params: { lr: '0.1', optimizer: 'adam' },
  tags: { team: 'ml' },
  metrics: {
    loss: { value: 0.25, step: 2, timestamp: 3 },
    acc: { value: 0.9, step: 2, timestamp: 3 },
  },
  files: [
    { name: 'model.onnx', size_bytes: 20, sha256: null, content_type: null, created_at: '2026-11-30T10:00:30Z' },
    { name: 'model.pkl', size_bytes: 10, sha256: null, content_type: null, created_at: '2026-11-30T10:00:31Z' },
  ],
};

function renderPage(url = '/runs/run-1234567890') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/runs/:runId" element={<TrackedRunPage runId="run-1234567890" />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('TrackedRunPage', () => {
  beforeEach(() => {
    get.mockReset().mockResolvedValue(RUN);
    metrics.mockReset().mockResolvedValue({
      loss: [
        { step: 0, value: 1, timestamp: 1 },
        { step: 2, value: 0.25, timestamp: 3 },
      ],
      acc: [
        { step: 0, value: 0.5, timestamp: 1 },
        { step: 2, value: 0.9, timestamp: 3 },
      ],
    });
    registerModel.mockReset();
    artifacts.mockReset().mockResolvedValue({
      path: '',
      entries: [
        { name: 'model.onnx', path: 'model.onnx', is_dir: false, size_bytes: 20 },
        { name: 'model.pkl', path: 'model.pkl', is_dir: false, size_bytes: 10 },
      ],
    });
    patchRun.mockReset().mockResolvedValue({});
    registerLogged.mockReset();
    modelArtifacts.mockReset().mockResolvedValue({ path: '', entries: [] });
    authConfig.mockReset().mockResolvedValue({ tracking_onnx_enabled: true });
    access.mockReset().mockResolvedValue({ can_edit: true, can_manage: false });
  });

  it('shows the name, the from-code badge and a chart per metric', async () => {
    renderPage();
    expect(await screen.findByRole('heading', { name: /baseline/ })).toBeInTheDocument();
    expect(screen.getByText('From code')).toBeInTheDocument();
    expect(await screen.findAllByRole('img')).toHaveLength(2);
    expect(screen.getByRole('img', { name: 'loss over steps, 2 points' })).toBeInTheDocument();
    const table = screen.getAllByRole('table')[0]!;
    expect(within(table).getByText('0.25')).toBeInTheDocument();
  });

  it('lists params and tags', async () => {
    renderPage('/runs/run-1234567890?tab=params');
    expect(await screen.findByText('optimizer')).toBeInTheDocument();
    expect(screen.getByText('adam')).toBeInTheDocument();
    expect(screen.getByText('team')).toBeInTheDocument();
  });

  it('offers registering only for ONNX files and keeps pickles as downloads', async () => {
    renderPage('/runs/run-1234567890?tab=files');
    expect(await screen.findByText('model.onnx')).toBeInTheDocument();
    expect(await screen.findAllByRole('button', { name: 'Register as model' })).toHaveLength(1);
    expect(screen.getByText(/never opens pickle files/)).toBeInTheDocument();
  });

  it('registers an ONNX file as a model', async () => {
    registerModel.mockResolvedValue({ id: 'pl1', name: 'my-model', version: 1 });
    renderPage('/runs/run-1234567890?tab=files');
    await userEvent.click(await screen.findByRole('button', { name: 'Register as model' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Model name'), { target: { value: 'my-model' } });
    fireEvent.change(within(dialog).getByPlaceholderText('age, income, tenure'), { target: { value: 'a, b' } });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register as model' }));
    await waitFor(() => expect(registerModel).toHaveBeenCalled());
    expect(registerModel.mock.calls[0]![0]).toBe('run-1234567890');
    const body = registerModel.mock.calls[0]![1] as Record<string, unknown>;
    expect(String(body.name)).toBe('my-model');
    expect(String(body.file)).toBe('model.onnx');
    expect(String(body.input_columns)).toBe('a,b');
    expect(await screen.findByText('Registered my-model (version 1).')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open models' })).toHaveAttribute('href', '/workspaces/w1/models');
  });

  it('disables registration with the reason where ONNX registration is switched off', async () => {
    authConfig.mockResolvedValue({ tracking_onnx_enabled: false });
    renderPage('/runs/run-1234567890?tab=files');
    expect(
      await screen.findByText("Registering ONNX models from code isn't available yet on the hosted service."),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Register as model' })).toBeDisabled();
  });

  it('hides model registration from viewers', async () => {
    access.mockResolvedValue({ can_edit: false, can_manage: false });
    renderPage('/runs/run-1234567890?tab=files');
    await screen.findByText('model.onnx');
    await waitFor(() => expect(access).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'Register as model' })).not.toBeInTheDocument();
  });

  it('explains how to log with plain HTTP (no library of ours)', async () => {
    renderPage('/runs/run-1234567890?tab=howto');
    expect(await screen.findByText('Python (requests)')).toBeInTheDocument();
    expect(screen.getByText('JavaScript (fetch)')).toBeInTheDocument();
    const ex = loggingExamples('https://app.example.com', 'exp-1', 'r1');
    for (const code of Object.values(ex)) {
      expect(code).toContain('https://app.example.com/api/v1/tracking');
      expect(code.toLowerCase()).not.toMatch(/pip install|import pycaret|import mlflow/);
    }
    expect(ex.curl).toContain('/runs/r1/metrics');
  });

  it('shows an empty state while no metric is logged', async () => {
    metrics.mockResolvedValue({});
    renderPage();
    expect(await screen.findByText('No metrics logged yet')).toBeInTheDocument();
  });

  it('offers Retry when the run cannot be loaded', async () => {
    get.mockRejectedValueOnce(new Error('boom'));
    renderPage();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('heading', { name: /baseline/ })).toBeInTheDocument();
  });

  it('shows the parent and the nested runs in the header', async () => {
    get.mockResolvedValue({ ...RUN, parent_run_id: 'parent-abcdef', children: 3 });
    renderPage();
    expect(await screen.findByRole('link', { name: 'Parent run parent-a' })).toHaveAttribute('href', '/runs/parent-abcdef');
    expect(screen.getByRole('link', { name: '3 nested runs' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/tracking?parent=run-1234567890',
    );
  });

  it('saves the notes of the run', async () => {
    get.mockResolvedValue({ ...RUN, notes: 'first' });
    renderPage('/runs/run-1234567890?tab=notes');
    const box = await screen.findByRole('textbox', { name: 'Notes' });
    expect(box).toHaveValue('first');
    expect(screen.getByRole('button', { name: 'Save notes' })).toBeDisabled();
    fireEvent.change(box, { target: { value: 'hello **there**' } });
    await userEvent.click(screen.getByRole('button', { name: 'Save notes' }));
    await waitFor(() => expect(patchRun).toHaveBeenCalledWith('run-1234567890', { notes: 'hello **there**' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Preview' }));
    expect(screen.getByText('there')).toBeInTheDocument();
  });

  it('shows notes read-only to viewers', async () => {
    access.mockResolvedValue({ can_edit: false, can_manage: false });
    get.mockResolvedValue({ ...RUN, notes: 'readme text' });
    renderPage('/runs/run-1234567890?tab=notes');
    expect(await screen.findByText('readme text')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Notes' })).not.toBeInTheDocument();
  });

  it('lists the input datasets with a short digest and a link', async () => {
    get.mockResolvedValue({
      ...RUN,
      inputs: [
        { dataset_id: 'd1', data_source_id: 'ds1', name: 'train.csv', digest: 'abcdef1234567890', context: 'training', source_type: 'csv' },
      ],
    });
    renderPage('/runs/run-1234567890?tab=inputs');
    expect(await screen.findByRole('link', { name: 'train.csv' })).toHaveAttribute('href', '/workspaces/w1/datasets/ds1');
    expect(screen.getByText('abcdef12')).toBeInTheDocument();
    expect(screen.getByText('training')).toBeInTheDocument();
  });

  it('shows logged models with their signature and registers one', async () => {
    get.mockResolvedValue({
      ...RUN,
      models: [
        {
          id: 'm1',
          name: 'clf',
          flavor: 'sklearn',
          status: 'ready',
          signature: { inputs: [{ name: 'age', type: 'double' }], outputs: [{ type: 'long' }] },
          file_count: 2,
          file_bytes: 1024,
        },
      ],
    });
    registerLogged.mockResolvedValue({ version: 1, registered_model_name: 'clf-prod', deployable: false });
    renderPage('/runs/run-1234567890?tab=models');
    expect(await screen.findByText('clf')).toBeInTheDocument();
    expect(screen.getByText('Flavor: sklearn')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Signature/ }));
    expect(screen.getByText('age: double')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Register' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Not deployable here/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Registered model name'), { target: { value: 'clf-prod' } });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Register' }));
    await waitFor(() => expect(registerLogged).toHaveBeenCalledWith('m1', { registered_model_name: 'clf-prod' }));
    expect(await screen.findByText('Registered clf-prod (version 1).')).toBeInTheDocument();
  });

  it('smooths the curves: the raw line stays as a faint trace', async () => {
    const { container } = renderPage();
    await screen.findAllByRole('img');
    expect(container.querySelectorAll('svg[role="img"] path')).toHaveLength(2);
    fireEvent.change(screen.getByRole('slider', { name: 'Smoothing' }), { target: { value: '0.6' } });
    await waitFor(() => expect(container.querySelectorAll('svg[role="img"] path')).toHaveLength(4));
  });

  it('draws a log y axis and labels elapsed time on the x axis', async () => {
    metrics.mockResolvedValue({
      loss: [
        { step: 0, value: 1000, timestamp: 1000 },
        { step: 1, value: 0.001, timestamp: 61000 },
      ],
    });
    renderPage();
    await screen.findByRole('img');
    await userEvent.click(screen.getByRole('switch', { name: 'Log scale (y)' }));
    expect(screen.getAllByText('0.001').length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('radio', { name: 'Elapsed time' }));
    expect(screen.getAllByText('1m 00s').length).toBeGreaterThan(0);
  });

  it('keeps system metrics in their own section', async () => {
    metrics.mockResolvedValue({
      loss: [{ step: 0, value: 1, timestamp: 1 }],
      'system/cpu': [{ step: 0, value: 40, timestamp: 1 }],
    });
    renderPage();
    const heading = await screen.findByRole('heading', { name: /System metrics/ });
    const section = heading.closest('section')!;
    expect(within(section).getByRole('img', { name: 'system/cpu over steps, 1 points' })).toBeInTheDocument();
    expect(within(section).queryByRole('img', { name: /^loss/ })).not.toBeInTheDocument();
  });
});
