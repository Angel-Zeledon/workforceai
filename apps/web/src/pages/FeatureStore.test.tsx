import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { FeatureStore } from './FeatureStore';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  materialize: vi.fn(),
  materializations: vi.fn(),
  online: vi.fn(),
  lineage: vi.fn(),
  versions: vi.fn(),
  trainingSets: vi.fn(),
  sources: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.sources, profile: vi.fn() },
  featureStoreApi: {
    list: m.list,
    get: m.get,
    materialize: m.materialize,
    materializations: m.materializations,
    online: m.online,
    lineage: m.lineage,
    versions: m.versions,
    trainingSets: m.trainingSets,
    update: vi.fn(),
    remove: vi.fn(),
    create: vi.fn(),
    previewTrainingSet: vi.fn(),
    buildTrainingSet: vi.fn(),
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

const view = {
  id: 'fv-1',
  workspace_id: 'ws-1',
  project_id: null,
  name: 'customer_stats',
  version: 2,
  is_latest: true,
  description: 'Orders and spend per customer',
  owner_id: 'u1',
  owner_name: 'Ana',
  tags: ['sales'],
  data_source_id: 'ds-1',
  data_source_name: 'orders.csv',
  entity_keys: ['customer_id'],
  timestamp_column: 'as_of',
  features: [
    { name: 'orders_90d', dtype: 'int', description: 'Orders in the last 90 days' },
    { name: 'spend_90d', dtype: 'float' },
  ],
  ttl_seconds: 2592000,
  online_enabled: true,
  status: 'active',
  online_row_count: 40,
  freshness: {
    state: 'fresh',
    last_materialized_at: '2026-12-01T10:00:00Z',
    newest_event_at: '2026-12-01T00:00:00Z',
    age_seconds: 60,
    expected_every_seconds: 3600,
    last_status: 'ok',
    last_error_code: null,
  },
  schedule: { job_id: 'j1', enabled: true, every_minutes: 60, last_run_at: null, last_status: null },
  drifted_features: ['orders_90d'],
  created_by: 'u1',
  created_at: '2026-12-01T09:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
};

const detail = {
  ...view,
  stats: {
    rows: 40,
    features: {
      orders_90d: { kind: 'numeric', dtype: 'int', count: 40, nulls: 0, null_share: 0, distinct: 40, min: 30, max: 69, mean: 49.5, std: 11.8, quantiles: {} },
      spend_90d: { kind: 'numeric', dtype: 'float', count: 40, nulls: 0, null_share: 0, distinct: 40, min: 300, max: 339, mean: 319.5, std: 11.8, quantiles: {} },
    },
    drift: {
      threshold: 0.2,
      features: { orders_90d: { psi: 0.31, drifted: true }, spend_90d: { psi: 0.01, drifted: false } },
      drifted: ['orders_90d'],
    },
  },
};

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/feature-store']}>
        <Routes>
          <Route path="/workspaces/:wsId/feature-store" element={<FeatureStore />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.list.mockResolvedValue([view]);
  m.get.mockResolvedValue(detail);
  m.trainingSets.mockResolvedValue([]);
  m.sources.mockResolvedValue([]);
  m.materializations.mockResolvedValue([]);
  m.online.mockResolvedValue({
    feature_view_id: 'fv-1',
    name: 'customer_stats',
    version: 2,
    freshness: view.freshness,
    results: [{ entity: { customer_id: 'C5' }, status: 'found', values: { orders_90d: 35, spend_90d: 305 } }],
  });
});

describe('FeatureStore', () => {
  it('lists views, shows the selected one with drift, and reads online values', async () => {
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByRole('button', { name: /customer_stats/ })).toBeInTheDocument();
    expect(screen.getByText('Drift: orders_90d')).toBeInTheDocument();
    // The first view opens on its own: features with statistics and drift.
    expect(await screen.findByText('Orders in the last 90 days')).toBeInTheDocument();
    expect(screen.getAllByText(/0.31/).length).toBeGreaterThan(0);
    expect(screen.getAllByText('Fresh').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('tab', { name: 'Try it' }));
    await user.type(screen.getByLabelText('customer_id'), 'C5');
    await user.click(screen.getByRole('button', { name: 'Read values' }));
    await waitFor(() => expect(m.online).toHaveBeenCalledWith('fv-1', [{ customer_id: 'C5' }]));
    expect(await screen.findByTestId('online-result')).toHaveTextContent('35');
  });

  it('shows the empty state and hides writes from readers', async () => {
    m.canWrite.value = false;
    m.list.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('No feature views yet')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New feature view' })).not.toBeInTheDocument();
  });

  it('fills a failed refresh's values into its sentence and never shows placeholders', async () => {
    const user = userEvent.setup();
    const failed = {
      ...view.freshness,
      state: 'stale',
      last_status: 'error',
      last_error_code: 'online_feature_rows_limit_reached',
      last_error_params: { rows: 40, used: 0, cap: 30 },
    };
    m.get.mockResolvedValue({ ...detail, freshness: failed });
    m.materializations.mockResolvedValue([
      {
        id: 'r1',
        feature_view_id: 'fv-1',
        trigger: 'manual',
        status: 'error',
        rows_read: null,
        rows_written: null,
        rows_deleted: null,
        error_code: 'online_feature_rows_limit_reached',
        error_params: null,
        started_at: '2026-12-01T10:00:00Z',
        finished_at: '2026-12-01T10:00:01Z',
        drift: null,
      },
    ]);
    renderPage();
    await user.click(await screen.findByRole('tab', { name: 'Freshness' }));
    expect(await screen.findByTestId('refresh-error')).toHaveTextContent('Publishing 40 rows');
    await screen.findByText('Failed');
    // The older run kept no values: only the generic line, no "{{rows}}".
    expect(document.body.textContent).not.toMatch(/\{\{/);
  });

  it('refreshes the online values on request', async () => {
    const user = userEvent.setup();
    m.materialize.mockResolvedValue({ materialization: { status: 'ok' }, feature_view: view });
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Refresh now' }));
    await waitFor(() => expect(m.materialize).toHaveBeenCalledWith('fv-1'));
  });
});
