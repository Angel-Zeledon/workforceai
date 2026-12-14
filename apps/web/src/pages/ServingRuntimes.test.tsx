import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ServingRuntime, ServingRuntimeList } from '@/api/types';
import { ServingRuntimes } from './ServingRuntimes';

const listMock = vi.fn();
const createMock = vi.fn();
const updateMock = vi.fn();
const removeMock = vi.fn();
const healthMock = vi.fn();
const startMock = vi.fn();
const stopMock = vi.fn();
const manifestsMock = vi.fn();
const applyMock = vi.fn();
const llmMock = vi.fn();
const targetsListMock = vi.fn();
const poolsListMock = vi.fn();
const access = { isAdmin: true, canWrite: true };

vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => access,
}));

vi.mock('@/api/endpoints', () => ({
  servingRuntimesApi: {
    list: (ws: string) => listMock(ws),
    create: (ws: string, body: unknown) => createMock(ws, body),
    update: (id: string, body: unknown) => updateMock(id, body),
    remove: (id: string) => removeMock(id),
    health: (id: string) => healthMock(id),
    start: (id: string) => startMock(id),
    stop: (id: string) => stopMock(id),
    downloadManifests: (id: string, name: string, format: string) => manifestsMock(id, name, format),
    applyToTarget: (id: string, body: unknown) => applyMock(id, body),
    llm: (id: string) => llmMock(id),
  },
  deployTargetsApi: { list: (ws: string) => targetsListMock(ws) },
  gpuPoolsApi: { list: (ws: string) => poolsListMock(ws) },
}));

function runtime(over: Partial<ServingRuntime> = {}): ServingRuntime {
  return {
    id: 'rt-1',
    workspace_id: 'ws-1',
    name: 'fast-pool',
    min_replicas: 1,
    max_replicas: 1,
    scale_to_zero: true,
    autoscale_metric: 'rps',
    autoscale_target: 40,
    gpu: false,
    gpu_count: 0,
    cpu: 2,
    memory_mb: 2048,
    max_models: 4,
    status: 'stopped',
    status_detail: null,
    checked_at: null,
    created_at: '2026-12-01T00:00:00Z',
    deployments: [{ id: 'd-1', endpoint_slug: 'churn', status: 'active' }],
    ...over,
  };
}

function data(items: ServingRuntime[], over: Partial<ServingRuntimeList> = {}): ServingRuntimeList {
  return {
    items,
    launcher: 'process',
    limits: { max_serving_runtimes: 1, max_runtime_replicas: 1, gpu_allowed: false, runtimes: items.length },
    ...over,
  };
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/compute']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/compute" element={<ServingRuntimes />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const m of [listMock, createMock, updateMock, removeMock, healthMock, startMock, stopMock, manifestsMock, applyMock, llmMock, targetsListMock, poolsListMock]) {
    m.mockReset();
  }
  poolsListMock.mockResolvedValue({ items: [{ id: 'gp-1', name: 'a100', gpus_free: 2 }] });
  targetsListMock.mockResolvedValue({ items: [{ id: 'tg-1', name: 'prod-eks', kind: 'kubernetes' }] });
  access.isAdmin = true;
});

describe('ServingRuntimes', () => {
  it('lists runtimes with their deployments, scaling and the evaluation limits', async () => {
    listMock.mockResolvedValue(data([runtime()]));
    mount();
    expect(await screen.findByText('fast-pool')).toBeInTheDocument();
    expect(listMock).toHaveBeenCalledWith('ws-1');
    expect(screen.getByText('Stopped')).toBeInTheDocument();
    expect(screen.getByText(/Deployments: churn/)).toBeInTheDocument();
    expect(screen.getByText(/scales on Requests per second \(target 40\)/)).toBeInTheDocument();
    expect(screen.getByText(/1 of 1 runtimes, up to 1 replicas each/)).toBeInTheDocument();
    // At the cap: adding is disabled.
    expect(screen.getByRole('button', { name: 'Add runtime' })).toBeDisabled();
  });

  it('creates a runtime with the form values', async () => {
    listMock.mockResolvedValue(data([], { limits: { max_serving_runtimes: 3, max_runtime_replicas: 4, gpu_allowed: true, runtimes: 0 } }));
    createMock.mockResolvedValue(runtime());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add runtime' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name'), 'gpu-pool');
    const max = within(dialog).getByLabelText('Most replicas');
    await user.clear(max);
    await user.type(max, '3');
    await user.click(within(dialog).getByRole('switch', { name: 'Scale to zero when idle' }));
    await user.selectOptions(within(dialog).getByLabelText(/Scale on/), 'latency');
    await user.type(within(dialog).getByLabelText('Target p95 (ms)'), '150');
    await user.click(within(dialog).getByRole('switch', { name: 'Use GPUs' }));
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith('ws-1', {
        name: 'gpu-pool',
        min_replicas: 1,
        max_replicas: 3,
        scale_to_zero: true,
        autoscale_metric: 'latency',
        autoscale_target: 150,
        gpu: true,
        gpu_count: 1,
        cpu: 1,
        memory_mb: 1024,
        max_models: 4,
        engine: 'standard',
        gpu_pool_id: null,
        engine_config: null,
      }),
    );
  });

  it('refuses more replicas than the evaluation allows', async () => {
    listMock.mockResolvedValue(data([], { limits: { max_serving_runtimes: 1, max_runtime_replicas: 1, gpu_allowed: false, runtimes: 0 } }));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add runtime' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name'), 'pool');
    const max = within(dialog).getByLabelText('Most replicas');
    await user.clear(max);
    await user.type(max, '2');
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(within(dialog).getByRole('switch', { name: 'Use GPUs' })).toBeDisabled();
  });

  it('starts a stopped runtime, checks health and downloads manifests', async () => {
    listMock.mockResolvedValue(data([runtime()]));
    startMock.mockResolvedValue(runtime({ status: 'starting' }));
    healthMock.mockResolvedValue({ status: 'ready', ready: true, models_loaded: 2, detail: null, checked_at: null });
    manifestsMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Start' }));
    await waitFor(() => expect(startMock).toHaveBeenCalledWith('rt-1'));
    await user.click(screen.getByRole('button', { name: 'Check health' }));
    expect(await screen.findByText(/models loaded: 2/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Kubernetes manifest' }));
    await waitFor(() => expect(manifestsMock).toHaveBeenCalledWith('rt-1', 'fast-pool', 'kubernetes'));
    await user.click(screen.getByRole('button', { name: 'Compose file' }));
    await waitFor(() => expect(manifestsMock).toHaveBeenCalledWith('rt-1', 'fast-pool', 'compose'));
  });

  it('creates a vLLM runtime on a GPU pool', async () => {
    listMock.mockResolvedValue(data([], { limits: { max_serving_runtimes: 3, max_runtime_replicas: 4, gpu_allowed: true, runtimes: 0 } }));
    createMock.mockResolvedValue(runtime());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add runtime' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Name'), 'llm');
    await user.selectOptions(within(dialog).getByLabelText('Engine'), 'vllm');
    const save = within(dialog).getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();
    await user.type(within(dialog).getByLabelText('Model (name or path)'), 'meta/llama');
    await user.type(within(dialog).getByLabelText('Max context length'), '4096');
    await user.selectOptions(within(dialog).getByLabelText('Quantization'), 'awq');
    await user.selectOptions(within(dialog).getByLabelText(/GPU pool/), 'gp-1');
    await user.click(save);
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(createMock.mock.calls[0]![1]).toMatchObject({
      name: 'llm',
      engine: 'vllm',
      gpu_pool_id: 'gp-1',
      engine_config: { model: 'meta/llama', max_model_len: 4096, dtype: 'auto', quantization: 'awq' },
    });
  });

  it('applies a runtime to a Kubernetes target', async () => {
    listMock.mockResolvedValue(data([runtime()]));
    applyMock.mockResolvedValue({ target_id: 'tg-1', namespace: 'models', applied: ['Deployment/fast-pool'] });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Apply to a Kubernetes target' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(await within(dialog).findByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(applyMock).toHaveBeenCalledWith('rt-1', { target_id: 'tg-1' }));
    expect(await within(dialog).findByText(/Applied in models/)).toBeInTheDocument();
  });

  it('shows the LLM gateway settings of a vLLM runtime only', async () => {
    listMock.mockResolvedValue(data([runtime({ engine: 'vllm' }), runtime({ id: 'rt-2', name: 'plain' })]));
    llmMock.mockResolvedValue({
      provider: { kind: 'openai_compatible', protocol: 'openai', base_url: 'http://llm:8000/v1', model: 'meta/llama' },
      served_model_name: 'llama',
      model: 'meta/llama',
      runtime_url: 'http://llm:8000',
    });
    const user = userEvent.setup();
    mount();
    await screen.findByText('plain');
    expect(screen.getAllByRole('button', { name: 'LLM gateway settings' })).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'LLM gateway settings' }));
    expect(await screen.findByDisplayValue('http://llm:8000/v1')).toBeInTheDocument();
    expect(llmMock).toHaveBeenCalledWith('rt-1');
  });

  it('has no start button when the server does not launch runtimes', async () => {
    listMock.mockResolvedValue(data([runtime()], { launcher: 'external' }));
    mount();
    await screen.findByText('fast-pool');
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
  });

  it('deletes after confirming', async () => {
    listMock.mockResolvedValue(data([runtime()]));
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('rt-1'));
  });

  it('hides admin actions from non-admins', async () => {
    access.isAdmin = false;
    listMock.mockResolvedValue(data([runtime()]));
    mount();
    await screen.findByText('fast-pool');
    expect(screen.queryByRole('button', { name: 'Add runtime' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Check health' })).toBeInTheDocument();
  });
});
