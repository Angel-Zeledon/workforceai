import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { DeployTarget, DeployTargetList, TargetDeployment } from '@/api/types';
import { DeployTargets } from './DeployTargets';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  remove: vi.fn(),
  test: vi.fn(),
  deployments: vi.fn(),
  deploy: vi.fn(),
  addRevision: vi.fn(),
  rollback: vi.fn(),
  sync: vi.fn(),
  setTraffic: vi.fn(),
  scaling: vi.fn(),
  removeDeployment: vi.fn(),
  poolsList: vi.fn(),
}));
const access = { isAdmin: true, canWrite: true };

vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => access }));
vi.mock('@/api/endpoints', () => ({
  deployTargetsApi: {
    list: m.list,
    create: m.create,
    remove: m.remove,
    test: m.test,
    deployments: m.deployments,
    deploy: m.deploy,
    addRevision: m.addRevision,
    rollback: m.rollback,
    sync: m.sync,
    setTraffic: m.setTraffic,
    scaling: m.scaling,
    removeDeployment: m.removeDeployment,
  },
  gpuPoolsApi: { list: m.poolsList, create: vi.fn(), update: vi.fn(), remove: vi.fn() },
}));

function target(over: Partial<DeployTarget> = {}): DeployTarget {
  return {
    id: 'tg-1',
    workspace_id: 'ws-1',
    name: 'prod-eks',
    kind: 'kubernetes',
    config: { namespace: 'models', mode: 'deployment' },
    credentials: 'stored',
    status: 'ok',
    status_detail: null,
    checked_at: '2026-12-08T10:00:00Z',
    deployments: 1,
    kit_target: 'kubernetes',
    autoscale_metrics: ['cpu', 'none'],
    scale_to_zero: false,
    partial_traffic: false,
    ...over,
  };
}

function lists(items: DeployTarget[], over: Partial<DeployTargetList['limits']> = {}): DeployTargetList {
  return {
    items,
    limits: {
      max_deploy_targets: 5,
      max_target_deployments: 10,
      max_target_replicas: 4,
      max_gpu_pool_gpus: 8,
      targets: items.length,
      deployments: 1,
      ambient_credentials: false,
      ...over,
    },
    kinds: [],
  };
}

function deployment(over: Partial<TargetDeployment> = {}): TargetDeployment {
  return {
    id: 'td-1',
    target_id: 'tg-1',
    workspace_id: 'ws-1',
    name: 'churn',
    engine: 'kit',
    state: 'ready',
    endpoint_url: 'https://churn.example.com/predict',
    autoscale: { min_replicas: 1, max_replicas: 2, metric: 'cpu', scale_to_zero: false },
    resources: null,
    gpu_pool_id: null,
    current_revision_id: 'rv-2',
    external_deployment_id: null,
    revisions: [
      { id: 'rv-1', seq: 1, slot: 'stable', label: 'v1', ids: {}, image: null, args: [], env_names: [], percent: 20, state: 'live', note: null },
      { id: 'rv-2', seq: 2, slot: 'canary', label: 'v2', ids: {}, image: null, args: [], env_names: [], percent: 80, state: 'live', note: 'faster' },
    ],
    ...over,
  };
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/compute']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/compute" element={<DeployTargets />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const f of Object.values(m)) f.mockReset();
  access.isAdmin = true;
  access.canWrite = true;
  m.deployments.mockResolvedValue({ items: [] });
  m.poolsList.mockResolvedValue({ items: [] });
});

describe('DeployTargets', () => {
  it('lists targets with kind, status, last test and the models with their traffic', async () => {
    m.list.mockResolvedValue(lists([target()]));
    m.deployments.mockResolvedValue({ items: [deployment()] });
    mount();
    expect(await screen.findByText('prod-eks')).toBeInTheDocument();
    expect(screen.getByText('Kubernetes')).toBeInTheDocument();
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.getByText(/last test/)).toBeInTheDocument();
    expect(await screen.findByText('churn')).toBeInTheDocument();
    expect(screen.getByText('Ready')).toBeInTheDocument();
    expect(screen.getByText('https://churn.example.com/predict')).toBeInTheDocument();
    expect(screen.getByText('20%')).toBeInTheDocument();
    expect(screen.getByText('80%')).toBeInTheDocument();
  });

  it('shows the evaluation cap and stops adding targets at it', async () => {
    m.list.mockResolvedValue(lists([target()], { max_deploy_targets: 1, targets: 1 }));
    mount();
    expect(await screen.findByText(/1 of 1 targets/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Connect target' })).toBeDisabled();
  });

  it('tests a connection and reports the identity', async () => {
    m.list.mockResolvedValue(lists([target()]));
    m.test.mockResolvedValue({ ok: true, detail: null, identity: 'system:serviceaccount:models:pycaret' });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText(/Identity: system:serviceaccount/)).toBeInTheDocument();
    expect(m.test).toHaveBeenCalledWith('tg-1');
  });

  it('validates the connect dialog per kind and sends config and credentials apart', async () => {
    m.list.mockResolvedValue(lists([]));
    m.create.mockResolvedValue(target());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Connect target' }));
    const dialog = await screen.findByRole('dialog');
    const save = within(dialog).getByRole('button', { name: 'Connect' });
    expect(save).toBeDisabled();
    await user.type(within(dialog).getByLabelText('Name'), 'eks');
    expect(save).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Cluster address/), 'https://k8s.example.com');
    expect(save).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Access token/), 'tok');
    expect(save).toBeEnabled();
    await user.selectOptions(within(dialog).getByLabelText('Kubernetes mode'), 'kserve');
    await user.click(save);
    await waitFor(() =>
      expect(m.create).toHaveBeenCalledWith('ws-1', {
        name: 'eks',
        kind: 'kubernetes',
        config: { api_server: 'https://k8s.example.com', mode: 'kserve' },
        credentials: { token: 'tok' },
      }),
    );
  });

  it('asks for the AWS fields on SageMaker and offers ambient credentials only when allowed', async () => {
    m.list.mockResolvedValue(lists([], { ambient_credentials: true }));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Connect target' }));
    const dialog = await screen.findByRole('dialog');
    await user.selectOptions(within(dialog).getByLabelText('Where'), 'sagemaker');
    expect(within(dialog).getByLabelText(/Execution role ARN/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/Secret access key/)).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText('Name'), 'aws');
    await user.type(within(dialog).getByLabelText(/Region/), 'eu-west-1');
    await user.type(within(dialog).getByLabelText(/Execution role ARN/), 'arn:aws:iam::123456789012:role/sm');
    expect(within(dialog).getByRole('button', { name: 'Connect' })).toBeDisabled();
    await user.click(within(dialog).getByLabelText('Use the server\'s own credentials'));
    expect(within(dialog).queryByLabelText(/Secret access key/)).toBeNull();
    expect(within(dialog).getByRole('button', { name: 'Connect' })).toBeEnabled();
  });

  it('hides the ambient option when the server does not allow it', async () => {
    m.list.mockResolvedValue(lists([]));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Connect target' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText('Use the server\'s own credentials')).toBeNull();
  });

  it('deploys a model with only the autoscale metrics of the target and shows the monitor key once', async () => {
    m.list.mockResolvedValue(
      lists([target({ kind: 'sagemaker', autoscale_metrics: ['rps', 'cpu', 'none'], partial_traffic: true })]),
    );
    m.deploy.mockResolvedValue({ ...deployment(), monitor: { id: 'x1', key: 'pcm_SECRET', key_prefix: 'pcm_' } });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Deploy a model' }));
    const dialog = await screen.findByRole('dialog');
    const metric = within(dialog).getByLabelText(/Scale on/) as HTMLSelectElement;
    expect(Array.from(metric.options).map((o) => o.value)).toEqual(['rps', 'cpu', 'none']);
    // No scale-to-zero on this target.
    expect(within(dialog).queryByText('Scale to zero when idle')).toBeNull();
    await user.type(within(dialog).getByLabelText('Deployment name'), 'churn');
    await user.type(within(dialog).getByLabelText('Registered model version ID'), 'v-9');
    await user.click(within(dialog).getByLabelText(/Monitor this deployment/));
    await user.click(within(dialog).getByRole('button', { name: 'Deploy' }));
    await waitFor(() => expect(m.deploy).toHaveBeenCalled());
    const [id, body] = m.deploy.mock.calls[0]!;
    expect(id).toBe('tg-1');
    expect(body).toMatchObject({
      name: 'churn',
      engine: 'kit',
      registered_model_version_id: 'v-9',
      monitor: true,
      autoscale: { min_replicas: 1, max_replicas: 1, metric: 'cpu' },
    });
    expect(await screen.findByDisplayValue('pcm_SECRET')).toBeInTheDocument();
  });

  it('refuses more replicas than the evaluation cap', async () => {
    m.list.mockResolvedValue(lists([target()]));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Deploy a model' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Deployment name'), 'a');
    await user.type(within(dialog).getByLabelText('Registered model version ID'), 'v');
    const max = within(dialog).getByLabelText('Most replicas');
    await user.clear(max);
    await user.type(max, '9');
    expect(within(dialog).getByRole('button', { name: 'Deploy' })).toBeDisabled();
  });

  it('creates a canary revision, and a plain Kubernetes target only allows a full switch', async () => {
    m.list.mockResolvedValue(lists([target({ partial_traffic: false })]));
    m.deployments.mockResolvedValue({ items: [deployment()] });
    m.addRevision.mockResolvedValue(deployment());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'New revision' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText(/Traffic to the new revision/)).toBeDisabled();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('sends the traffic percent of a canary revision on targets that split traffic', async () => {
    m.list.mockResolvedValue(lists([target({ kind: 'vertex', partial_traffic: true })]));
    m.deployments.mockResolvedValue({ items: [deployment()] });
    m.addRevision.mockResolvedValue(deployment());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'New revision' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText('Registered model version ID'), 'v-10');
    const pct = within(dialog).getByLabelText(/Traffic to the new revision/);
    await user.clear(pct);
    await user.type(pct, '15');
    await user.click(within(dialog).getByRole('button', { name: 'Create revision' }));
    await waitFor(() =>
      expect(m.addRevision).toHaveBeenCalledWith('td-1', { registered_model_version_id: 'v-10', traffic_percent: 15 }),
    );
  });

  it('rolls back after confirming', async () => {
    m.list.mockResolvedValue(lists([target()]));
    m.deployments.mockResolvedValue({ items: [deployment()] });
    m.rollback.mockResolvedValue(deployment());
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Roll back' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Roll back' }));
    await waitFor(() => expect(m.rollback).toHaveBeenCalledWith('td-1'));
  });

  it('hides write actions from members who cannot administer', async () => {
    access.isAdmin = false;
    access.canWrite = false;
    m.list.mockResolvedValue(lists([target()]));
    m.deployments.mockResolvedValue({ items: [deployment()] });
    mount();
    await screen.findByText('prod-eks');
    expect(screen.queryByRole('button', { name: 'Connect target' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Deploy a model' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Roll back' })).toBeNull();
  });
});
