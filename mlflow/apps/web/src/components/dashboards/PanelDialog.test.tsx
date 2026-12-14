import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PanelDialog } from '@/components/dashboards/PanelDialog';

vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: vi.fn().mockResolvedValue([{ id: 'ds1', name: 'Orders' }]) },
  askDataApi: { schema: vi.fn().mockResolvedValue({ columns: [{ name: 'region', kind: 'categorical', distinct: 3 }, { name: 'placed', kind: 'datetime', distinct: 9 }] }) },
  deploymentsApi: { list: vi.fn().mockResolvedValue([]) },
  queriesApi: { saved: { list: vi.fn().mockResolvedValue({ items: [] }) } },
}));
vi.mock('@/api/metrics', async (orig) => ({
  ...(await orig<typeof import('@/api/metrics')>()),
  metricsApi: { list: vi.fn().mockResolvedValue({ items: [{ slug: 'net', name: 'Net sales', status: 'approved' }] }) },
}));
vi.mock('@/api/semantic', async (orig) => ({
  ...(await orig<typeof import('@/api/semantic')>()),
  semanticApi: {
    list: vi.fn().mockResolvedValue({ items: [{ id: 'm1', name: 'Revenue model' }], can_write: true, max_models: null }),
    get: vi.fn().mockResolvedValue({
      id: 'm1',
      spec: {
        entities: [{ key: 'orders', label: 'Orders', data_source_id: 'ds1', columns: [{ name: 'region', role: 'dimension' }, { name: 'placed', role: 'date' }, { name: 'secret', role: 'dimension', hidden: true }] }],
        measures: [{ key: 'rev', label: 'Revenue' }, { key: 'cnt', label: 'Orders count' }],
        relationships: [],
        hierarchies: [],
      },
    }),
  },
}));
vi.mock('@/api/pivot', async (orig) => ({
  ...(await orig<typeof import('@/api/pivot')>()),
  pivotApi: { list: vi.fn().mockResolvedValue([{ id: 'p1', name: 'Weekly cohorts', kind: 'cohort' }, { id: 'p2', name: 'Plain pivot', kind: 'pivot' }]) },
}));
vi.mock('@/api/dashboardsDepth', async (orig) => ({
  ...(await orig<typeof import('@/api/dashboardsDepth')>()),
  dashboardsDepthApi: { schema: vi.fn().mockRejectedValue(new Error('offline')) },
}));

function open(props: Partial<Parameters<typeof PanelDialog>[0]> = {}) {
  const onSave = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PanelDialog open workspaceId="w1" initial={null} takenIds={[]} onSave={onSave} onClose={vi.fn()} dashboards={[{ id: 'd2', name: 'Returns' }]} calcs={[{ id: 'aov', label: 'Average order', formula: 'safe_div(net, orders)' }]} {...props} />
    </QueryClientProvider>,
  );
  return { onSave, user: userEvent.setup() };
}

describe('PanelDialog (depth)', () => {
  it('offers every panel kind', () => {
    open();
    const kinds = within(screen.getByLabelText('Kind')).getAllByRole('option').map((o) => o.getAttribute('value'));
    expect(kinds).toEqual(['kpi', 'gauge', 'table', 'bar', 'line', 'area', 'stacked_bar', 'stacked_area', 'combo', 'pie', 'funnel', 'scatter', 'heatmap', 'retention', 'map', 'text']);
  });

  it('builds a gauge with a scale, a conditional rule and a calculated column', async () => {
    const { onSave, user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'gauge');
    await user.type(screen.getByLabelText('Panel title'), 'Quota');
    await screen.findByRole('option', { name: 'Orders' });
    await user.selectOptions(screen.getByLabelText('Data source'), 'ds1');
    await screen.findByRole('option', { name: 'Net sales' });
    await user.selectOptions(screen.getByLabelText('Metric'), 'net');
    const max = screen.getByLabelText('Scale maximum');
    await user.clear(max);
    await user.type(max, '200');
    await user.click(screen.getByRole('button', { name: 'Add a rule' }));
    await user.click(screen.getByLabelText('Average order'));
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave.mock.calls[0]?.[0]).toMatchObject({
      kind: 'gauge',
      title: 'Quota',
      data_source_id: 'ds1',
      metric: 'net',
      limit: 1,
      gauge: { min: 0, max: 200 },
      format: [{ op: 'gt', value: 0, tone: 'good' }],
      calc: ['aov'],
    });
  });

  it('keeps a chart-only option off a panel of another kind', async () => {
    const { onSave, user } = open({ initial: { id: 'g', kind: 'gauge', title: 'G', width: 3, height: 2, data_source_id: 'ds1', metric: 'net', limit: 1, gauge: { min: 0, max: 5 } } });
    await user.selectOptions(screen.getByLabelText('Kind'), 'kpi');
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    expect(onSave.mock.calls[0]?.[0]).not.toHaveProperty('gauge');
  });

  it('builds a panel over a semantic model: only the model, no data source or metric', async () => {
    const { onSave, user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'bar');
    await user.type(screen.getByLabelText('Panel title'), 'Revenue by region');
    await user.selectOptions(screen.getByLabelText('Based on'), 'semantic');
    await screen.findByRole('option', { name: 'Revenue model' });
    await user.selectOptions(screen.getByLabelText('Semantic model'), 'm1');
    await user.click(await screen.findByLabelText('Revenue'));
    await user.click(screen.getByLabelText('Orders / region'));
    // a hidden column is not offered
    expect(screen.queryByLabelText(/secret/)).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    const saved = onSave.mock.calls[0]?.[0];
    expect(saved.semantic).toEqual({ model_id: 'm1', request: { measures: ['rev'], dimensions: [{ entity: 'orders', column: 'region' }] } });
    expect(saved).not.toHaveProperty('data_source_id');
    expect(saved).not.toHaveProperty('metric');
    expect(saved).not.toHaveProperty('group_by');
  });

  it('needs at least one measure for a semantic panel', async () => {
    const { user } = open();
    await user.type(screen.getByLabelText('Panel title'), 'x');
    await user.selectOptions(screen.getByLabelText('Based on'), 'semantic');
    await screen.findByRole('option', { name: 'Revenue model' });
    await user.selectOptions(screen.getByLabelText('Semantic model'), 'm1');
    expect(screen.getByRole('status')).toHaveTextContent('at least one measure');
    expect(screen.getByRole('button', { name: 'Save panel' })).toBeDisabled();
  });

  it('a retention matrix takes a saved cohort pivot only', async () => {
    const { onSave, user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'retention');
    await user.type(screen.getByLabelText('Panel title'), 'Retention');
    expect(screen.getByRole('status')).toHaveTextContent('saved cohort pivot');
    await user.selectOptions(screen.getByLabelText('Based on'), 'pivot');
    const pick = await screen.findByLabelText('Saved pivot');
    await waitFor(() => expect(within(pick).getAllByRole('option').length).toBe(2));
    expect(within(pick).queryByRole('option', { name: /Plain pivot/ })).toBeNull();
    await user.selectOptions(pick, 'p1');
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    const saved = onSave.mock.calls[0]?.[0];
    expect(saved).toMatchObject({ kind: 'retention', pivot_id: 'p1' });
    expect(saved).not.toHaveProperty('data_source_id');
  });

  it('a heat map or scatter cannot be built from a metric', async () => {
    const { user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'heatmap');
    await user.type(screen.getByLabelText('Panel title'), 'Heat');
    expect(screen.getByRole('status')).toHaveTextContent('saved question');
  });

  it('sets a drill-down to another dashboard and asks for the target', async () => {
    const { onSave, user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'bar');
    await user.type(screen.getByLabelText('Panel title'), 'By region');
    await screen.findByRole('option', { name: 'Orders' });
    await user.selectOptions(screen.getByLabelText('Data source'), 'ds1');
    await screen.findByRole('option', { name: 'Net sales' });
    await user.selectOptions(screen.getByLabelText('Metric'), 'net');
    await screen.findByRole('option', { name: 'region' });
    await user.selectOptions(screen.getByLabelText('Group by'), 'region');
    await user.selectOptions(screen.getByLabelText('When a mark is clicked'), 'drill');
    await user.selectOptions(screen.getByLabelText('Drill down to'), 'dashboard');
    expect(screen.getByText('Choose the dashboard to open.')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Dashboard to open'), 'd2');
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    expect(onSave.mock.calls[0]?.[0]).toMatchObject({ on_click: 'drill', drill: { to: 'dashboard', dashboard_id: 'd2' } });
  });

  it('keeps the phone options and drops empty ones', async () => {
    const { onSave, user } = open();
    await user.type(screen.getByLabelText('Panel title'), 'Total');
    await screen.findByRole('option', { name: 'Orders' });
    await user.selectOptions(screen.getByLabelText('Data source'), 'ds1');
    await screen.findByRole('option', { name: 'Net sales' });
    await user.selectOptions(screen.getByLabelText('Metric'), 'net');
    await user.type(screen.getByLabelText('Position on a phone'), '2');
    await user.click(screen.getByLabelText('Hide on a phone'));
    await user.type(screen.getByLabelText('Mark the data as stale after (hours)'), '12');
    await user.click(screen.getByRole('button', { name: 'Save panel' }));
    expect(onSave.mock.calls[0]?.[0]).toMatchObject({ mobile: { order: 2, hide: true }, stale_after_hours: 12 });
  });

  it('lets a text panel carry only the phone options', async () => {
    const { user } = open();
    await user.selectOptions(screen.getByLabelText('Kind'), 'text');
    expect(screen.getByLabelText('Position on a phone')).toBeInTheDocument();
    expect(screen.queryByText('Conditional formatting')).toBeNull();
    expect(screen.queryByLabelText('When a mark is clicked')).toBeNull();
  });
});
