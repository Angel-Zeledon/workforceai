import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Dashboards } from './Dashboards';
import { DashboardPage } from './DashboardPage';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  remove: vi.fn(),
  get: vi.fn(),
  render: vi.fn(),
  save: vi.fn(),
  versions: vi.fn(),
  shares: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dashboardsApi: {
    list: (...a: unknown[]) => m.list(...a),
    create: (...a: unknown[]) => m.create(...a),
    remove: (...a: unknown[]) => m.remove(...a),
    get: (...a: unknown[]) => m.get(...a),
    render: (...a: unknown[]) => m.render(...a),
    save: (...a: unknown[]) => m.save(...a),
    versions: (...a: unknown[]) => m.versions(...a),
    shares: (...a: unknown[]) => m.shares(...a),
  },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
}));
vi.mock('@/api/dashboardsDepth', async (orig) => ({
  ...(await orig<typeof import('@/api/dashboardsDepth')>()),
  dashboardsDepthApi: {
    schema: vi.fn().mockRejectedValue(new Error('offline')),
    comments: { list: vi.fn().mockResolvedValue({ items: [], total: 0 }) },
    templates: { list: vi.fn().mockResolvedValue({ items: [], max_templates: 10 }) },
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const SUMMARY = {
  id: 'd1',
  workspace_id: 'w1',
  name: 'Weekly sales',
  current_version: 2,
  created_by: 'u1',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
  panel_count: 2,
};
const SPEC = {
  title: 'Weekly sales',
  description: null,
  filters: [{ id: 'period', type: 'date_range', label: 'Period' }],
  panels: [
    { id: 'net', kind: 'kpi', title: 'Net sales', width: 3, height: 2, data_source_id: 'ds', metric: 'net_sales', limit: 1 },
    { id: 'note', kind: 'text', title: '', width: 12, height: 2, text: 'Read me' },
  ],
};
const RENDER = {
  id: 'd1',
  name: 'Weekly sales',
  version: 2,
  title: 'Weekly sales',
  description: null,
  filter_defs: SPEC.filters,
  panels: [
    { id: 'net', kind: 'kpi', title: 'Net sales', width: 3, height: 2, error: null, value: 1234, unit: null, currency: null, metric: null },
    { id: 'note', kind: 'text', title: '', width: 12, height: 2, text: 'Read me', error: null },
  ],
  filters: { date: null, values: {} },
  elapsed_ms: 12,
};

function wrap(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/dashboards" element={<Dashboards />} />
          <Route path="/workspaces/:wsId/dashboards/:dashboardId" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Dashboards list', () => {
  beforeEach(() => {
    m.canWrite = true;
    m.list.mockReset().mockResolvedValue({ items: [SUMMARY], can_write: true, max_dashboards: 5, limits: { panels: 24, filters: 6 } });
    m.create.mockReset().mockResolvedValue({ ...SUMMARY, id: 'd2', spec: SPEC, note: null });
    m.remove.mockReset().mockResolvedValue(undefined);
  });

  it('lists dashboards with the usage cap and links to each', async () => {
    wrap('/workspaces/w1/dashboards');
    const link = await screen.findByRole('link', { name: 'Weekly sales' });
    expect(link).toHaveAttribute('href', '/workspaces/w1/dashboards/d1');
    expect(screen.getByText('1 of 5 dashboards used')).toBeInTheDocument();
  });

  it('creates an empty dashboard and opens it in the editor', async () => {
    const user = userEvent.setup();
    m.get.mockReset().mockResolvedValue({ ...SUMMARY, id: 'd2', spec: SPEC, note: null });
    m.render.mockReset().mockResolvedValue(RENDER);
    wrap('/workspaces/w1/dashboards');
    await user.click(await screen.findByRole('button', { name: 'New dashboard' }));
    await user.type(screen.getByLabelText('Name'), 'Churn');
    await user.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]?.[1]).toMatchObject({ title: 'Churn', panels: [] });
    expect(await screen.findByRole('button', { name: 'Close editor' })).toBeInTheDocument();
  });

  it('hides write actions from viewers', async () => {
    m.canWrite = false;
    wrap('/workspaces/w1/dashboards');
    await screen.findByRole('link', { name: 'Weekly sales' });
    expect(screen.queryByRole('button', { name: 'New dashboard' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull();
  });
});

describe('Dashboard page', () => {
  beforeEach(() => {
    m.canWrite = true;
    m.get.mockReset().mockResolvedValue({ ...SUMMARY, spec: SPEC, note: null });
    m.render.mockReset().mockResolvedValue(RENDER);
    m.save.mockReset().mockResolvedValue({ ...SUMMARY, current_version: 3, spec: { ...SPEC, title: 'Renamed' }, note: null });
    m.versions.mockReset().mockResolvedValue({ current_version: 2, items: [] });
    m.shares.mockReset().mockResolvedValue({ sharing_enabled: true, items: [] });
  });

  it('renders the panels and re-renders with the applied filters', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1');
    expect(await screen.findByText('Read me')).toBeInTheDocument();
    expect(screen.getByLabelText('Net sales: 1,234')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Last N days'), '30');
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));
    await waitFor(() => expect(m.render).toHaveBeenLastCalledWith('d1', { date: { last_days: 30 } }));
  });

  it('saves a renamed dashboard as a new version against the version it edited', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1?edit=1');
    const title = await screen.findByLabelText('Title');
    await user.clear(title);
    await user.type(title, 'Renamed');
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(m.save).toHaveBeenCalled());
    expect(m.save.mock.calls[0]?.[0]).toBe('d1');
    expect(m.save.mock.calls[0]?.[1]).toMatchObject({ title: 'Renamed' });
    expect(m.save.mock.calls[0]?.[2]).toBe(2);
    expect(await screen.findByText('Saved as version 3.')).toBeInTheDocument();
  });

  it('shows no editor to viewers', async () => {
    m.canWrite = false;
    wrap('/workspaces/w1/dashboards/d1?edit=1');
    await screen.findByText('Read me');
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(screen.queryByLabelText('Title')).toBeNull();
  });
});
