import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Datasets } from './Datasets';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  list: vi.fn(),
  refresh: vi.fn(),
  autoGet: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { get: m.get },
  datasetsApi: { list: m.list, refresh: m.refresh },
  autoRefreshApi: { get: m.autoGet, put: vi.fn(), accept: vi.fn() },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

function renderPage(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/datasets/ds-1']}>
        <Routes>
          <Route path="/workspaces/:wsId/datasets/:dataSourceId" element={<Datasets />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return qc;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.get.mockResolvedValue({ id: 'ds-1', name: 'iris', kind: 'csv_upload' });
  m.list.mockResolvedValue([]);
  m.refresh.mockResolvedValue({ id: 'v2', version: 2, schema_json: { columns: [] } });
  m.autoGet.mockResolvedValue({
    data_source_id: 'ds-1',
    refreshable: true,
    reason: null,
    last_refreshed_at: '2026-11-28T10:00:00Z',
    last_checked_at: '2026-11-29T03:00:00Z',
    last_status: 'ok',
    last_error_code: null,
    failures_in_a_row: 0,
    schedule: null,
    settings: {
      keep: 5,
      schema_policy: 'pause',
      notify: true,
      on_change: { retrain_deployment_ids: [], rerun_pipeline_ids: [], drift_check: false },
    },
    held: null,
    history: [],
    linked: { pipelines: [], deployments: [] },
  });
});

describe('Datasets', () => {
  it('shows the 60-day order warning of a Shopify source, even after a scheduled refresh', async () => {
    m.get.mockResolvedValue({
      id: 'ds-1',
      name: 'orders',
      kind: 'shopify',
      warnings: [{ code: 'shopify_orders_limited_60d', message: 'server text' }],
    });
    renderPage();
    expect(await screen.findByTestId('data-source-warning')).toHaveTextContent(
      /only see orders from the last 60 days/,
    );
  });

  it('hides Refresh for read-only roles', async () => {
    m.canWrite.value = false;
    renderPage();
    expect((await screen.findAllByText('iris')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /refresh now|actualizar ahora/i })).toBeNull();
  });

  it('refresh invalidates the profile and explore caches', async () => {
    const qc = renderPage();
    qc.setQueryData(['datasets', 'ds-1', 'profile'], { stale: true });
    qc.setQueryData(['data-source', 'ds-1', 'profile-explore'], { stale: true });
    await userEvent.click(await screen.findByRole('button', { name: /refresh now|actualizar ahora/i }));
    await waitFor(() => expect(m.refresh).toHaveBeenCalledWith('ds-1'));
    await waitFor(() => {
      expect(qc.getQueryState(['datasets', 'ds-1', 'profile'])?.isInvalidated).toBe(true);
      expect(qc.getQueryState(['data-source', 'ds-1', 'profile-explore'])?.isInvalidated).toBe(true);
    });
  });

  it('shows versions and data-source load errors', async () => {
    m.list.mockRejectedValue(new Error('versions boom'));
    m.get.mockRejectedValue(new Error('source boom'));
    renderPage();
    expect(await screen.findByText(/versions boom/)).toBeInTheDocument();
    expect(await screen.findByText(/source boom/)).toBeInTheDocument();
  });
});

describe('Datasets careless-user states', () => {
  it('a deleted data source says so and links back to the list', async () => {
    m.get.mockRejectedValue(Object.assign(new Error('nf'), { response: { status: 404 } }));
    renderPage();
    expect(await screen.findByText(/no longer exists|ya no existe/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /back to the data list|volver a la lista de datos/i })).toHaveAttribute(
      'href',
      '/workspaces/ws-1/datasets',
    );
  });
});
