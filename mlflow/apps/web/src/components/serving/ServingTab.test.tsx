import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { DeploymentServing, ServingRuntime } from '@/api/types';
import { ServingTab } from './ServingTab';

const getMock = vi.fn();
const updateMock = vi.fn();
const runtimesMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  servingApi: {
    get: (id: string) => getMock(id),
    update: (id: string, body: unknown) => updateMock(id, body),
    rollouts: () => Promise.resolve({ items: [] }),
    startRollout: vi.fn(),
    rolloutAction: vi.fn(),
    loadTest: vi.fn(),
  },
  servingRuntimesApi: {
    list: (ws: string) => runtimesMock(ws),
    health: vi.fn(),
  },
  challengersApi: {
    list: () => Promise.resolve({ champion: null, items: [], limits: {} }),
  },
  asyncPredictionsApi: { list: () => Promise.resolve({ items: [] }) },
  deploymentsApi: { endpoint: () => new Promise(() => {}) },
  streamConsumersApi: {
    list: () =>
      Promise.resolve({
        items: [],
        limits: { max_stream_consumers: 2, consumers: 0 },
        platform_available: true,
        kafka_available: false,
      }),
  },
}));

function runtime(over: Partial<ServingRuntime> = {}): ServingRuntime {
  return {
    id: 'rt-1',
    workspace_id: 'ws-1',
    name: 'fast-pool',
    min_replicas: 1,
    max_replicas: 1,
    scale_to_zero: false,
    autoscale_metric: 'cpu',
    autoscale_target: 70,
    gpu: false,
    gpu_count: 0,
    cpu: 1,
    memory_mb: 1024,
    max_models: 4,
    status: 'ready',
    status_detail: null,
    checked_at: null,
    created_at: '2026-12-01T00:00:00Z',
    deployments: [],
    ...over,
  };
}

function serving(over: Partial<DeploymentServing> = {}): DeploymentServing {
  return {
    deployment_id: 'd-1',
    config: {
      mode: 'in_process',
      runtime_id: null,
      fallback_in_process: true,
      batching: { enabled: false, max_rows: 64, window_ms: 10 },
      slo: { p95_ms: 200, error_rate: 0.01, window_seconds: 300 },
    },
    runtime: null,
    slo: {
      state: 'breach',
      window_seconds: 300,
      requests: 1234,
      error_rate: 0.05,
      p50_ms: 12,
      p95_ms: 340,
      p99_ms: 510,
      targets: { p95_ms: 200, error_rate: 0.01 },
      breached_at: '2026-12-08T10:00:00Z',
    },
    rollout: null,
    last_load_test: null,
    launcher: 'external',
    ...over,
  };
}

function mount(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ServingTab deploymentId="d-1" workspaceId="ws-1" slug="churn" canWrite={canWrite} isAdmin />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  getMock.mockReset();
  updateMock.mockReset();
  runtimesMock.mockReset();
  runtimesMock.mockResolvedValue({
    items: [runtime()],
    launcher: 'external',
    limits: { max_serving_runtimes: 1, max_runtime_replicas: 1, gpu_allowed: false, runtimes: 1 },
  });
});

describe('ServingTab', () => {
  it('renders the config and the live SLO figures from the API', async () => {
    getMock.mockResolvedValue(serving());
    mount();
    expect(await screen.findByText('Out of target')).toBeInTheDocument();
    expect(screen.getByText('1,234')).toBeInTheDocument();
    expect(screen.getByText('340 ms')).toBeInTheDocument();
    expect(screen.getByText('510 ms')).toBeInTheDocument();
    expect(screen.getByText('5.0%')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Inside the app' })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByLabelText('p95 target (ms)')).toHaveValue(200);
  });

  it('shows the within-target chip when the SLO is met', async () => {
    getMock.mockResolvedValue(
      serving({
        slo: { ...serving().slo, state: 'ok', p95_ms: 90, error_rate: 0, breached_at: null },
      }),
    );
    mount();
    expect(await screen.findByText('Within target')).toBeInTheDocument();
  });

  it('PUTs the runtime choice', async () => {
    getMock.mockResolvedValue(serving());
    updateMock.mockResolvedValue(serving());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('radio', { name: 'Dedicated runtime' }));
    await user.selectOptions(await screen.findByLabelText('Runtime'), 'rt-1');
    const saves = screen.getAllByRole('button', { name: 'Save' });
    await user.click(saves[0]!);
    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('d-1', {
        mode: 'dedicated',
        runtime_id: 'rt-1',
        fallback_in_process: true,
      }),
    );
  });

  it('PUTs the SLO targets as a nested object, percent turned into a share', async () => {
    getMock.mockResolvedValue(serving());
    updateMock.mockResolvedValue(serving());
    const user = userEvent.setup();
    mount();
    const p95 = await screen.findByLabelText('p95 target (ms)');
    await user.clear(p95);
    await user.type(p95, '250');
    const err = screen.getByLabelText('Error rate target (%)');
    await user.clear(err);
    await user.type(err, '2');
    await user.click(screen.getByRole('button', { name: 'Save targets' }));
    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('d-1', {
        slo: { p95_ms: 250, error_rate: 0.02, window_seconds: 300 },
      }),
    );
  });

  it('PUTs batching settings', async () => {
    getMock.mockResolvedValue(serving());
    updateMock.mockResolvedValue(serving());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('switch', { name: 'Group requests that arrive close together' }));
    const rows = screen.getByLabelText('Most rows per batch');
    await user.clear(rows);
    await user.type(rows, '32');
    const saves = screen.getAllByRole('button', { name: 'Save' });
    await user.click(saves[saves.length - 1]!);
    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('d-1', {
        batching: { enabled: true, max_rows: 32, window_ms: 10 },
      }),
    );
  });

  it('hides the save buttons for read-only members', async () => {
    getMock.mockResolvedValue(serving());
    mount(false);
    await screen.findByText('Out of target');
    expect(screen.queryByRole('button', { name: 'Save targets' })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'Dedicated runtime' })).not.toBeInTheDocument();
  });
});
