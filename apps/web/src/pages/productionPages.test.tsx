import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';

const patchRuleMock = vi.fn();
const driftListMock = vi.fn();

const DRIFT_REPORTS = [
  {
    id: 'r-high',
    deployment_id: 'd1',
    created_at: '2026-11-10T00:00:00Z',
    feature_drift_json: { a: { score: 0.5 }, b: { score: 0.4 }, c: { score: 0.3 } },
  },
  {
    id: 'r-low',
    deployment_id: 'd1',
    created_at: '2026-11-09T00:00:00Z',
    feature_drift_json: { a: { score: 0.01 } },
  },
];

const DEPLOYMENT = {
  id: 'd1',
  workspace_id: 'ws-1',
  endpoint_slug: 'churn-prod',
  status: 'active',
  auth_mode: 'api-key',
  pipeline_id: null,
  inference_count: 1234,
  error_count: 2,
  p50_latency_ms: 4.25,
  p95_latency_ms: null,
  last_inference_at: null,
  created_at: '2026-01-01T00:00:00Z',
};

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'WS' }) },
  deploymentsApi: { list: () => Promise.resolve([DEPLOYMENT]) },
  driftApi: { list: () => driftListMock() },
  monitoringApi: {
    listRules: () =>
      Promise.resolve([
        {
          id: 'rule-1',
          workspace_id: 'ws-1',
          deployment_id: 'd1',
          name: 'Slow p95',
          metric: 'p95_latency_ms',
          comparator: 'gt',
          threshold: 500,
          window_seconds: 300,
          destination_kind: 'slack',
          destination_config: {},
          enabled: true,
          last_fired_at: null,
          last_status: 'fired',
          last_error: null,
          created_at: null,
          created_by: 'u',
        },
      ]),
    patchRule: (id: string, body: unknown) => patchRuleMock(id, body),
    deleteRule: () => Promise.resolve(),
    metrics: () => Promise.resolve({ points: [] }),
    createRule: () => Promise.resolve({}),
  },
}));

vi.mock('@/components/monitoring/DriftAlertsPanel', () => ({
  DriftAlertList: () => <div>drift-alert-list</div>,
}));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => <div>plotly-figure</div> }));

import { Deployments } from './Deployments';
import { DriftBody } from '@/components/monitoring/DriftBody';
import { MonitoringBody } from '@/components/monitoring/MonitoringBody';

function renderAt(el: ReactElement, path: string, route: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  patchRuleMock.mockResolvedValue({});
  driftListMock.mockResolvedValue(DRIFT_REPORTS);
});

describe('production pages (Studio v2 restyle)', () => {
  it('Deployments: plain-language status, access and latency from the API', async () => {
    renderAt(<Deployments />, '/workspaces/ws-1/deployments', '/workspaces/:wsId/deployments');
    const table = await screen.findByRole('table');
    expect(within(table).getByRole('link', { name: 'churn-prod' })).toHaveAttribute(
      'href',
      '/deployments/d1',
    );
    expect(within(table).getByText('Active')).toBeInTheDocument();
    expect(within(table).getByText('API key')).toBeInTheDocument();
    expect(within(table).getByText('1,234')).toBeInTheDocument();
    expect(within(table).getByText('4.3 ms')).toBeInTheDocument();
    // The phone layout carries the same row as a list.
    expect(screen.getByRole('list', { name: 'Deployments' })).toBeInTheDocument();
  });

  it('Deployments: the search box filters by endpoint and says when nothing matches', async () => {
    const user = userEvent.setup();
    renderAt(<Deployments />, '/workspaces/ws-1/deployments', '/workspaces/:wsId/deployments');
    await screen.findByRole('table');
    const box = screen.getByRole('searchbox');
    await user.type(box, 'zzz-nothing');
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.getByText(/zzz-nothing/)).toBeInTheDocument();
    await user.clear(box);
    await user.type(box, 'churn');
    expect(await screen.findByRole('table')).toBeInTheDocument();
  });

  it('Deployments: the Health tab (?tab=health) hosts the monitoring and drift bodies', async () => {
    renderAt(<Deployments />, '/workspaces/ws-1/deployments?tab=health', '/workspaces/:wsId/deployments');
    expect(await screen.findByText('Alert rules')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Health', selected: true })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'churn-prod' })).toBeNull();
  });

  it('DriftBody: counts severities and filters by severity', async () => {
    const user = userEvent.setup();
    renderAt(<DriftBody wsId="ws-1" />, '/workspaces/ws-1/drift', '/workspaces/:wsId/drift');
    expect(await screen.findByText('drift-alert-list')).toBeInTheDocument();
    const table = await screen.findByRole('table');
    expect(within(table).getAllByRole('row')).toHaveLength(3); // header + 2 reports
    expect(within(table).getByText('3 / 3')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'High' }));
    expect(within(screen.getByRole('table')).getAllByRole('row')).toHaveLength(2);
    expect(within(screen.getByRole('table')).getByText('High')).toBeInTheDocument();
  });

  it('DriftDashboard: unscored features are "not monitored", outside counts, average and severity', async () => {
    driftListMock.mockResolvedValue([
      {
        id: 'r-pooled',
        deployment_id: 'd1',
        created_at: '2026-11-10T00:00:00Z',
        feature_drift_json: {
          amount: { score: 0.05, kind: 'psi', psi: 0.05 },
          // Placeholder scores: none of these may count as drift.
          zip: { score: 0.9, kind: 'not_monitored', psi: null, reason: 'no_common_level' },
          sku: { score: 0.9, kind: 'not_monitored', psi: null, reason: 'no_common_level' },
          user: { score: 0.9, kind: 'not_monitored', psi: null, reason: 'no_common_level' },
          rare: { score: 0, kind: 'insufficient_data', psi: null },
        },
      },
    ]);
    renderAt(<DriftBody wsId="ws-1" />, '/workspaces/ws-1/drift', '/workspaces/:wsId/drift');
    const table = await screen.findByRole('table');
    expect(within(table).getByText('0 / 1')).toBeInTheDocument();
    expect(within(table).getByText('3 not monitored')).toBeInTheDocument();
    expect(within(table).getByText('0.050')).toBeInTheDocument();
    expect(within(table).getByText('Low')).toBeInTheDocument();
    // Phone layout says the same.
    const list = screen.getByRole('list', { name: 'Drift reports' });
    expect(within(list).getByText(/0 of 1 features drifted · 3 not monitored/)).toBeInTheDocument();
  });

  it('DriftDashboard: a report with every feature not monitored reads "Not monitored", not "Low"', async () => {
    const user = userEvent.setup();
    driftListMock.mockResolvedValue([
      {
        id: 'r-all-pooled',
        deployment_id: 'd1',
        created_at: '2026-11-10T00:00:00Z',
        feature_drift_json: {
          zip: { score: 0, kind: 'not_monitored', psi: null, reason: 'no_common_level' },
          sku: { score: 0, kind: 'not_monitored', psi: null, reason: 'no_common_level' },
        },
      },
    ]);
    renderAt(<DriftBody wsId="ws-1" />, '/workspaces/ws-1/drift', '/workspaces/:wsId/drift');
    const table = await screen.findByRole('table');
    expect(within(table).getByText('Not monitored')).toBeInTheDocument();
    expect(within(table).queryByText('Low')).not.toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Low' }));
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Not monitored' }));
    expect(within(screen.getByRole('table')).getByText('Not monitored')).toBeInTheDocument();
  });

  it('MonitoringBody: readable rule sentence and a switch to disable it', async () => {
    const user = userEvent.setup();
    renderAt(<MonitoringBody wsId="ws-1" />, '/workspaces/ws-1/monitoring', '/workspaces/:wsId/monitoring');
    expect(await screen.findByText('Slow p95')).toBeInTheDocument();
    expect(screen.getByText('Fired')).toBeInTheDocument();
    expect(screen.getByText(/over 5 min, notify by Slack/)).toBeInTheDocument();
    await user.click(screen.getByRole('switch', { name: 'Disable Slow p95' }));
    await waitFor(() => expect(patchRuleMock).toHaveBeenCalledWith('rule-1', { enabled: false }));
  });
});
