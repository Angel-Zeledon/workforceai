import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { AutoscalePolicy, FleetAction, FleetList, FleetRow } from '@/api/fleet';
import { AutoscaleCard } from './AutoscaleCard';
import { EmbeddingDriftCard } from './EmbeddingDriftCard';
import { FleetTab } from './FleetTab';
import { PodLogsPanel } from './PodLogsPanel';
import { RunbooksPanel } from './RunbooksPanel';
import { budgetBar, fmtMoney } from './fleetUi';

const fleet = {
  list: vi.fn(),
  plan: vi.fn(),
  request: vi.fn(),
  actions: vi.fn(),
  approve: vi.fn(),
  reject: vi.fn(),
  cancel: vi.fn(),
  autoscale: vi.fn(),
  setAutoscale: vi.fn(),
  reconcile: vi.fn(),
  pods: vi.fn(),
  podLogs: vi.fn(),
  runbooks: vi.fn(),
  createRunbook: vi.fn(),
  updateRunbook: vi.fn(),
  removeRunbook: vi.fn(),
  workflows: vi.fn(),
  embeddingDrift: vi.fn(),
};
vi.mock('@/api/fleet', async (importOriginal) => {
  const actual = await importOriginal<object>();
  return { ...actual, fleetApi: new Proxy({}, { get: (_t, k: string) => (...a: unknown[]) => fleet[k as keyof typeof fleet](...a) }) };
});
vi.mock('@/api/endpoints', () => ({
  orchestrationApi: { list: () => Promise.resolve({ items: [], total: 0 }), createTrigger: vi.fn(), patchTrigger: vi.fn(), removeTrigger: vi.fn() },
  deploymentsApi: { list: () => Promise.resolve([]) },
  membersApi: { list: () => Promise.resolve([]) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ isAdmin: true, canWrite: true, role: 'admin', isLoading: false }) }));

function row(over: Partial<FleetRow> & { slug: string }): FleetRow {
  return {
    id: `id-${over.slug}`,
    status: 'active',
    model: { name: 'churn', version: 3 },
    owner: { id: 'u1', name: 'Ana', email: 'ana@example.com' },
    mode: 'in_process',
    runtime: null,
    slo: { state: 'ok', p95_target_ms: 200, error_target: 0.01, breached_at: null },
    budget: { window_days: 30, target_error_rate: 0.01, requests: 1000, errors: 2, allowed_errors: 10, remaining_pct: 80, burn_1h: 0.2, burn_6h: 0.1, state: 'ok' },
    latency: { p50_ms: 20, p95_ms: 90 },
    traffic: { requests_30d: 1000, errors_30d: 2, error_rate_30d: 0.002, requests_24h: 40, last_inference_at: '2026-12-14T08:00:00Z', total_requests: 1000, total_errors: 2 },
    drift: { state: 'stable', metric: 'feature_psi_max', value: 0.05, window_start: null },
    alerts: { open: 0, latest: null },
    cost: { last_30_days: 12.5, this_month: 5, currency: 'USD', priced: true },
    rollout_active: false,
    runbooks: 0,
    workflows: 0,
    health: 'healthy',
    ...over,
  };
}

function list(items: FleetRow[]): FleetList {
  return {
    items,
    total: items.length,
    limit: 200,
    offset: 0,
    facets: { health: { healthy: 1, critical: 1 } },
    summary: { endpoints: items.length, requests_30d: 2000, errors_30d: 5, cost_30d: 25, open_alerts: 1, slo_breaches: 1 },
    operator: { autoscaler: true },
    limits: { fleet_actions_per_day: 20, fleet_actions_today: 3, action_targets: 10 },
  };
}

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  for (const f of Object.values(fleet)) f.mockReset();
  fleet.actions.mockResolvedValue({ items: [] });
  fleet.runbooks.mockResolvedValue({ items: [], limit: 25 });
  fleet.workflows.mockResolvedValue({ items: [], limit: 5 });
});

describe('fleetUi', () => {
  it('draws the budget and formats money', () => {
    expect(budgetBar(62.4)).toEqual({ width: 62.4, label: '62%' });
    expect(budgetBar(-20)).toEqual({ width: 0, label: '-20%' });
    expect(budgetBar(null)).toEqual({ width: 0, label: '-' });
    expect(fmtMoney(3, 'USD', false)).toBe('-');
    expect(fmtMoney(3, 'USD', true)).toContain('3');
  });
});

describe('FleetTab', () => {
  const rows = [
    row({ slug: 'alpha', health: 'critical', slo: { state: 'breach', p95_target_ms: 50, error_target: null, breached_at: null }, alerts: { open: 2, latest: null } }),
    row({ slug: 'bravo', mode: 'dedicated', runtime: { id: 'r1', name: 'fraud', status: 'scaled_to_zero', min_replicas: 0, max_replicas: 4, replicas: 0, scale_to_zero: true, on_pool: true, autoscale_controller: true } }),
  ];

  it('lists every endpoint with its health, budget and runtime', async () => {
    fleet.list.mockResolvedValue(list(rows));
    mount(<FleetTab wsId="ws1" />);
    expect(await screen.findByRole('link', { name: 'alpha' })).toHaveAttribute('href', '/deployments/id-alpha');
    expect(screen.getByText('Critical')).toBeInTheDocument();
    expect(screen.getByText('SLO in breach')).toBeInTheDocument();
    expect(screen.getByText('2 open alerts')).toBeInTheDocument();
    expect(screen.getByText(/fraud: scaled to zero/)).toBeInTheDocument();
    expect(screen.getAllByText('80% left').length).toBe(2);
    expect(screen.getByText('Batch actions today: 3 of 20.')).toBeInTheDocument();
  });

  it('sends the sort and the filters to the server', async () => {
    fleet.list.mockResolvedValue(list(rows));
    const user = userEvent.setup();
    mount(<FleetTab wsId="ws1" />);
    await screen.findByRole('link', { name: 'alpha' });
    await user.click(screen.getByRole('button', { name: /Error budget/ }));
    await waitFor(() => expect(fleet.list).toHaveBeenLastCalledWith('ws1', expect.objectContaining({ sort: 'budget', order: 'asc' })));
    await user.click(screen.getByRole('button', { name: /Error budget/ }));
    await waitFor(() => expect(fleet.list).toHaveBeenLastCalledWith('ws1', expect.objectContaining({ sort: 'budget', order: 'desc' })));
    await user.type(screen.getByRole('searchbox', { name: 'Search endpoints' }), 'alp');
    await waitFor(() => expect(fleet.list).toHaveBeenLastCalledWith('ws1', expect.objectContaining({ q: 'alp' })));
    await user.selectOptions(screen.getByLabelText('Filter by health'), 'critical');
    await waitFor(() => expect(fleet.list).toHaveBeenLastCalledWith('ws1', expect.objectContaining({ health: 'critical' })));
  });

  it('plans a batch, then requests it', async () => {
    fleet.list.mockResolvedValue(list(rows));
    fleet.plan.mockResolvedValue({
      dry_run: true,
      action: 'pause',
      needs_approval: true,
      runnable: 2,
      plan: [
        { kind: 'deployment', id: 'id-alpha', label: 'alpha', will: 'paused', skip: null },
        { kind: 'deployment', id: 'id-bravo', label: 'bravo', will: null, skip: 'fleet_already_paused' },
      ],
    });
    fleet.request.mockResolvedValue({ id: 'a1' } as FleetAction);
    const user = userEvent.setup();
    mount(<FleetTab wsId="ws1" />);
    await screen.findByRole('link', { name: 'alpha' });
    expect(screen.queryByRole('toolbar')).not.toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'Select alpha' }));
    await user.click(screen.getByRole('checkbox', { name: 'Select bravo' }));
    const bar = screen.getByRole('toolbar', { name: 'Actions on the selection' });
    expect(within(bar).getByText('2 endpoints selected')).toBeInTheDocument();
    await user.click(within(bar).getByRole('button', { name: 'Pause' }));
    expect(await screen.findByText('It is already paused.')).toBeInTheDocument();
    expect(screen.getByText('This batch waits for another approver before it runs.')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Reason (optional)'), 'bad deploy');
    await user.click(screen.getByRole('button', { name: 'Request approval' }));
    await waitFor(() =>
      expect(fleet.request).toHaveBeenCalledWith(
        'ws1',
        expect.objectContaining({
          action: 'pause',
          reason: 'bad deploy',
          targets: [
            { kind: 'deployment', id: 'id-alpha', label: 'alpha' },
            { kind: 'deployment', id: 'id-bravo', label: 'bravo' },
          ],
        }),
      ),
    );
  });

  it('shows pending batches with approve and reject for an approver', async () => {
    fleet.list.mockResolvedValue(list(rows));
    const pending: FleetAction = {
      id: 'a1', workspace_id: 'ws1', action: 'rollback', state: 'pending_approval', needs_approval: true,
      targets: [{ kind: 'deployment', id: 'id-alpha', label: 'alpha' }], params: {}, plan: [], reason: 'regression',
      requested_by: { id: 'u2', name: 'Bo', email: 'bo@example.com' }, requested_at: '2026-12-14T09:00:00Z',
      decided_by: null, decided_at: null, decision_note: null, results: null, finished_at: null, can_decide: true,
    };
    fleet.actions.mockResolvedValue({ items: [pending] });
    fleet.approve.mockResolvedValue({ ...pending, state: 'done' });
    const user = userEvent.setup();
    mount(<FleetTab wsId="ws1" />);
    expect(await screen.findByText('Waiting for approval')).toBeInTheDocument();
    expect(screen.getByText('regression')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Approve and run' }));
    await waitFor(() => expect(fleet.approve).toHaveBeenCalledWith('a1'));
  });

  it('says so when the workspace has no endpoint', async () => {
    fleet.list.mockResolvedValue(list([]));
    mount(<FleetTab wsId="ws1" />);
    expect(await screen.findByText('No endpoints yet. Deploy a model to see it here.')).toBeInTheDocument();
  });
});

const policy = (over: Partial<AutoscalePolicy> = {}): AutoscalePolicy => ({
  runtime_id: 'r1', runtime: 'fraud', operator_enabled: true, enabled: true, active: true, on_pool: true, metric: 'rps', target: 10,
  min_replicas: 0, max_replicas: 4, scale_to_zero: true, idle_seconds: 600, scale_up_cooldown_seconds: 60,
  scale_down_cooldown_seconds: 300, max_step: 2, current_replicas: 0, last_rps: 0,
  last_decision: { desired: 0, reason: 'idle', from: 1, at: '2026-12-14T08:00:00Z', changed: true },
  last_scaled_at: null, last_checked_at: null, last_error: null, ...over,
});

describe('AutoscaleCard', () => {
  it('shows the state, switches it and runs a step', async () => {
    fleet.autoscale.mockResolvedValue(policy());
    fleet.setAutoscale.mockResolvedValue(policy({ enabled: false, active: false }));
    fleet.reconcile.mockResolvedValue({ step: {}, policy: policy({ current_replicas: 1 }) });
    const user = userEvent.setup();
    mount(<AutoscaleCard wsId="ws1" runtimeId="r1" isAdmin />);
    expect(await screen.findByText('Active')).toBeInTheDocument();
    expect(screen.getByText(/0 replicas now/)).toBeInTheDocument();
    expect(screen.getByText(/went to sleep \(idle\)/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Run one step now' }));
    await waitFor(() => expect(fleet.reconcile).toHaveBeenCalledWith('r1'));
    await user.click(screen.getByRole('switch', { name: 'Let the platform scale this runtime' }));
    await waitFor(() => expect(fleet.setAutoscale).toHaveBeenCalledWith('r1', { enabled: false }));
  });

  it('explains when the operator has not switched it on or the runtime is off a pool', async () => {
    fleet.autoscale.mockResolvedValue(policy({ operator_enabled: false, active: false, enabled: false, on_pool: false }));
    mount(<AutoscaleCard wsId="ws1" runtimeId="r1" isAdmin />);
    expect(await screen.findByText(/has not switched the platform autoscaler on/)).toBeInTheDocument();
    expect(screen.getByText(/Deploy this runtime on a compute pool/)).toBeInTheDocument();
    expect(screen.getByRole('switch')).toBeDisabled();
  });
});

describe('PodLogsPanel', () => {
  it('lists the pods and shows the masked log of the picked one', async () => {
    fleet.pods.mockResolvedValue({
      scope: 'runtime', id: 'r1',
      items: [{ name: 'serving-fraud-abc', phase: 'Running', ready: true, restarts: 2, reason: null, node: 'n1', ip: null, started_at: null, containers: ['serving', 'sidecar'] }],
    });
    fleet.podLogs.mockResolvedValue({ pod: 'serving-fraud-abc', container: null, previous: false, tail: 200, lines: ['hello', 'Authorization: Bearer ***'], truncated: false, note: null, max_lines: 2000 });
    const user = userEvent.setup();
    mount(<PodLogsPanel wsId="ws1" scope="runtime" id="r1" />);
    expect(await screen.findByText('serving-fraud-abc')).toBeInTheDocument();
    expect(screen.getByText('2 restarts')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Show logs' }));
    await waitFor(() => expect(fleet.podLogs).toHaveBeenCalledWith('ws1', 'serving-fraud-abc', expect.objectContaining({ scope: 'runtime', id: 'r1', tail: 200 })));
    expect(await screen.findByLabelText('Log of serving-fraud-abc')).toHaveTextContent('Authorization: Bearer ***');
  });

  it('says when there are no pods', async () => {
    fleet.pods.mockResolvedValue({ scope: 'runtime', id: 'r1', items: [] });
    mount(<PodLogsPanel wsId="ws1" scope="runtime" id="r1" />);
    expect(await screen.findByText('No pods found for this runtime yet.')).toBeInTheDocument();
  });
});

describe('RunbooksPanel', () => {
  it('lists runbooks with their steps and creates one', async () => {
    fleet.runbooks.mockResolvedValue({
      items: [{ id: 'rb1', workspace_id: 'ws1', deployment_id: null, match: 'slo_breach', title: 'SLO page', steps: ['Check the dashboard', 'Roll back'], url: 'https://wiki.example/slo', owner: 'ml-oncall', created_at: null }],
      limit: 25,
    });
    fleet.createRunbook.mockResolvedValue({});
    const user = userEvent.setup();
    mount(<RunbooksPanel wsId="ws1" canWrite />);
    expect(await screen.findByText('SLO page')).toBeInTheDocument();
    expect(screen.getByText('Check the dashboard')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'https://wiki.example/slo' })).toHaveAttribute('rel', 'noreferrer noopener');
    await user.click(screen.getByRole('button', { name: 'Add runbook' }));
    await user.type(screen.getByLabelText('Title'), 'Drift page');
    await user.type(screen.getByLabelText('Steps (one per line)'), 'Look at drift{enter}Retrain');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(fleet.createRunbook).toHaveBeenCalledWith('ws1', expect.objectContaining({ title: 'Drift page', steps: ['Look at drift', 'Retrain'], match: 'slo_breach', deployment_id: null })),
    );
  });
});

describe('EmbeddingDriftCard', () => {
  it('draws one chart per signal with its level', async () => {
    fleet.embeddingDrift.mockResolvedValue({
      deployment_id: 'd1', configured: true, text_columns: ['note'], embedding_columns: ['vec'], granularity: 'day',
      guide: {
        text_length_psi: { watch: 0.1, alarm: 0.25 }, text_token_js: { watch: 0.1, alarm: 0.3 }, text_oov_rate: { watch: 0.05, alarm: 0.2 },
        embedding_centroid_distance: { watch: 0.05, alarm: 0.15 }, embedding_mmd: { watch: 0.02, alarm: 0.1 },
      },
      series: [
        { window_start: '2026-12-10T00:00:00Z', rows: 50, text_length_psi: null, text_token_js: null, text_oov_rate: 0.01, embedding_centroid_distance: null, embedding_mmd: 0.01 },
        { window_start: '2026-12-11T00:00:00Z', rows: 50, text_length_psi: null, text_token_js: null, text_oov_rate: 0.01, embedding_centroid_distance: null, embedding_mmd: 0.2 },
      ],
      latest: { window_start: '2026-12-11T00:00:00Z', levels: { text_length_psi: 'no_data', text_token_js: 'no_data', text_oov_rate: 'stable', embedding_centroid_distance: 'no_data', embedding_mmd: 'alarm' }, details: {} },
      rules: [],
    });
    mount(<EmbeddingDriftCard deploymentId="d1" />);
    expect(await screen.findByText('Embedding MMD')).toBeInTheDocument();
    expect(screen.getByText('Alarm')).toBeInTheDocument();
    expect(screen.getByText('Unseen words')).toBeInTheDocument();
    expect(screen.queryByText('Embedding centroid distance')).not.toBeInTheDocument(); // never measured
    expect(screen.getByRole('img', { name: 'Embedding MMD: 0.2' })).toBeInTheDocument();
  });

  it('tells how to turn it on when no columns are chosen', async () => {
    fleet.embeddingDrift.mockResolvedValue({ deployment_id: 'd1', configured: false, text_columns: [], embedding_columns: [], granularity: 'day', guide: {}, series: [], latest: null, rules: [] });
    mount(<EmbeddingDriftCard deploymentId="d1" />);
    expect(await screen.findByText(/Choose the text or embedding columns/)).toBeInTheDocument();
  });
});
