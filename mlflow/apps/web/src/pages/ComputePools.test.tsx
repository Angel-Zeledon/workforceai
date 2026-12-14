import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ComputeOverview, ComputePool, ComputeUsage } from '@/api/types';
import { ComputePools } from './ComputePools';

const overviewMock = vi.fn();
const usageMock = vi.fn();
const createClusterMock = vi.fn();
const createPoolMock = vi.fn();
const putQuotaMock = vi.fn();
const queueMock = vi.fn();
const nodesMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  computePoolsApi: {
    overview: () => overviewMock(),
    usage: () => usageMock(),
    createCluster: (ws: string, body: unknown) => createClusterMock(ws, body),
    createPool: (ws: string, body: unknown) => createPoolMock(ws, body),
    putQuota: (pid: string, body: unknown) => putQuotaMock(pid, body),
    deleteQuota: () => Promise.resolve(),
    nodes: () => nodesMock(),
    queue: () => queueMock(),
    checkCluster: () => Promise.resolve({ status: 'ok', detail: null, server_version: 'v1.30', missing_permissions: [] }),
    deleteCluster: () => Promise.resolve(),
    deletePool: () => Promise.resolve(),
    updatePool: () => Promise.resolve({}),
    scaleDown: () => Promise.resolve({ stopped: 0 }),
  },
}));

function pool(over: Partial<ComputePool> = {}): ComputePool {
  return {
    id: 'p1', workspace_id: 'ws-1', cluster_id: 'c1', name: 'gpu-spot', purposes: ['training', 'automl'],
    image: null, cpu: 8, memory_gb: 32, gpu_count: 1, gpu_type: 'L4', gpu_resource: 'nvidia.com/gpu',
    node_selector: {}, tolerations: [], spot: true, spot_provider: 'gke', priority_class: null,
    min_nodes: 0, max_nodes: 4, idle_seconds: 600, grace_seconds: 60, max_queue_seconds: 3600,
    price_per_hour: null, enabled: true, created_at: '2026-12-09T10:00:00Z',
    nodes: { running: 1 }, nodes_active: 1, queued: 2, ...over,
  };
}

function overview(over: Partial<ComputeOverview> = {}): ComputeOverview {
  return {
    clusters: [{
      id: 'c1', workspace_id: 'ws-1', name: 'gke-prod', kind: 'kubeconfig', namespace: 'mymlflow-compute',
      context: null, status: 'ok', status_detail: null, server_version: 'v1.30.2', checked_at: null,
      created_at: '2026-12-09T10:00:00Z', pools: 1,
    }],
    pools: [pool()],
    limits: { max_compute_clusters: 1, max_compute_pools: 2, max_pool_nodes: 2, max_pool_gpus: 1 },
    server: { in_cluster_allowed: false, api_url_configured: true, notebook_runtime: 'agent', spot_providers: ['gke'] },
    ...over,
  };
}

const USAGE: ComputeUsage = {
  workspace_id: 'ws-1', nodes_active: 1, max_pool_nodes: 2,
  projects: [{
    project_id: 'pr1', project_name: 'Churn',
    quota: {
      project_id: 'pr1', priority: 'high', max_cpu: 16, max_memory_gb: 64, max_gpus: 1, max_concurrent_jobs: null,
      trial_cpu: 2, trial_memory_gb: 4, max_concurrent_trials: 3, is_default: false,
    },
    usage: { cpu: 8, memory_gb: 32, gpus: 1, jobs: 1, nodes: 1, local_trials: 2, gpu_hours_month: 3.5 },
    queued: 1,
  }],
};

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/compute']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/compute" element={<ComputePools />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  overviewMock.mockResolvedValue(overview());
  usageMock.mockResolvedValue(USAGE);
  queueMock.mockResolvedValue([
    { job_id: 'j1', kind: 'custom_train', created_at: '2026-12-09T10:00:00Z', project_id: 'pr1', project_name: 'Churn',
      priority: 'high', wait: 'quota_gpus', gang_size: 2, training_job_id: 't1', run_id: null },
  ]);
  nodesMock.mockResolvedValue([]);
});

describe('<ComputePools>', () => {
  it('lists clusters, pools and the usage of each project against its quota', async () => {
    render(wrap());
    expect(await screen.findByText('gke-prod')).toBeInTheDocument();
    expect(screen.getByText('gpu-spot')).toBeInTheDocument();
    expect(screen.getByText(/1 nodes up, 2 waiting/)).toBeInTheDocument();
    expect(await screen.findByText('Churn')).toBeInTheDocument();
    expect(screen.getByText('High priority')).toBeInTheDocument();
    expect(screen.getByText('3.5 GPU hours this month')).toBeInTheDocument();
  });

  it('shows why queued work waits', async () => {
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: 'Nodes and queue' }));
    expect(await screen.findByText('Project GPU limit')).toBeInTheDocument();
    expect(screen.getByText(/2 nodes/)).toBeInTheDocument();
    expect(screen.getByText('No node is running: the pool is scaled to zero.')).toBeInTheDocument();
  });

  it('connects a cluster with a kubeconfig', async () => {
    createClusterMock.mockResolvedValue({});
    overviewMock.mockResolvedValue(overview({ clusters: [], pools: [] }));
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: 'Connect a cluster' }));
    const form = screen.getByRole('form', { name: 'Connect a cluster' });
    await user.type(within(form).getByLabelText('Name'), 'eks');
    await user.type(within(form).getByLabelText(/Kubeconfig/, { selector: 'textarea' }), 'apiVersion: v1');
    await user.click(within(form).getByRole('button', { name: 'Connect' }));
    await waitFor(() => expect(createClusterMock).toHaveBeenCalledTimes(1));
    expect(createClusterMock).toHaveBeenCalledWith('ws-1', {
      name: 'eks', kind: 'kubeconfig', namespace: 'mymlflow-compute', kubeconfig: 'apiVersion: v1',
    });
  });

  it('adds a spot pool that scales to zero', async () => {
    createPoolMock.mockResolvedValue(pool());
    overviewMock.mockResolvedValue(overview({ pools: [] }));
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: 'Add a pool' }));
    const form = screen.getByRole('form', { name: 'Add a pool' });
    await user.type(within(form).getByLabelText('Name'), 'cpu-pool');
    await user.click(within(form).getByRole('checkbox', { name: /Spot/ }));
    await user.click(within(form).getByRole('button', { name: 'Add pool' }));
    await waitFor(() => expect(createPoolMock).toHaveBeenCalledTimes(1));
    expect(createPoolMock.mock.calls[0]![1]).toMatchObject({
      name: 'cpu-pool', cluster_id: 'c1', spot: true, spot_provider: 'generic', min_nodes: 0,
    });
  });

  it('saves a project quota', async () => {
    putQuotaMock.mockResolvedValue({});
    const user = userEvent.setup();
    render(wrap());
    await user.click(await screen.findByRole('button', { name: 'Edit quota' }));
    const form = screen.getByRole('form', { name: 'Quota of Churn' });
    await user.selectOptions(within(form).getByLabelText('Priority'), 'low');
    await user.clear(within(form).getByLabelText('Trials at once'));
    await user.type(within(form).getByLabelText('Trials at once'), '5');
    await user.click(within(form).getByRole('button', { name: 'Save quota' }));
    await waitFor(() => expect(putQuotaMock).toHaveBeenCalledTimes(1));
    expect(putQuotaMock.mock.calls[0]![0]).toBe('pr1');
    expect(putQuotaMock.mock.calls[0]![1]).toMatchObject({ priority: 'low', max_concurrent_trials: 5, trial_cpu: 2 });
  });
});
