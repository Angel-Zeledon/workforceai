/** Dashboard depth on the page: cross filters, drill, phone layout, export, comments, templates. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Dashboards } from './Dashboards';
import { DashboardPage } from './DashboardPage';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  render: vi.fn(),
  list: vi.fn(),
  create: vi.fn(),
  exportFn: vi.fn(),
  saveBlob: vi.fn(),
  commentsList: vi.fn(),
  commentsCreate: vi.fn(),
  rows: vi.fn(),
  tplList: vi.fn(),
  tplCreate: vi.fn(),
  tplRemove: vi.fn(),
  tplSave: vi.fn(),
  schemaCols: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dashboardsApi: {
    list: (...a: unknown[]) => m.list(...a),
    create: (...a: unknown[]) => m.create(...a),
    get: (...a: unknown[]) => m.get(...a),
    render: (...a: unknown[]) => m.render(...a),
    versions: vi.fn().mockResolvedValue({ current_version: 2, items: [] }),
    shares: vi.fn().mockResolvedValue({ sharing_enabled: true, items: [] }),
  },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([{ id: 'ds1', name: 'Orders' }]) },
  askDataApi: { schema: (...a: unknown[]) => m.schemaCols(...a) },
}));
vi.mock('@/api/dashboardsDepth', async (orig) => ({
  ...(await orig<typeof import('@/api/dashboardsDepth')>()),
  saveBlob: (...a: unknown[]) => m.saveBlob(...a),
  dashboardsDepthApi: {
    schema: vi.fn().mockRejectedValue(new Error('offline')),
    map: vi.fn(),
    export: (...a: unknown[]) => m.exportFn(...a),
    rows: (...a: unknown[]) => m.rows(...a),
    comments: {
      list: (...a: unknown[]) => m.commentsList(...a),
      create: (...a: unknown[]) => m.commentsCreate(...a),
      update: vi.fn(),
      remove: vi.fn(),
    },
    templates: {
      list: (...a: unknown[]) => m.tplList(...a),
      create: (...a: unknown[]) => m.tplCreate(...a),
      remove: (...a: unknown[]) => m.tplRemove(...a),
      save: (...a: unknown[]) => m.tplSave(...a),
    },
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const SUMMARY = { id: 'd1', workspace_id: 'w1', name: 'Sales', current_version: 2, created_by: 'u1', created_at: null, updated_at: null, panel_count: 3 };
const CLICK = { column: 'region', action: 'cross_filter', drill: null };
const spec = (panels: unknown[]) => ({ title: 'Sales', description: null, filters: [], panels });
const PANELS = [
  { id: 'sales', kind: 'bar', title: 'Sales by region', width: 6, height: 2, data_source_id: 'ds1', metric: 'net', group_by: { column: 'region' }, on_click: 'cross_filter' },
  { id: 'kpi', kind: 'kpi', title: 'Total', width: 3, height: 2, data_source_id: 'ds1', metric: 'net', mobile: { order: 1 } },
  { id: 'note', kind: 'text', title: '', width: 12, height: 2, text: 'Read me', mobile: { hide: true } },
];
const RESULT = {
  filter_defs: [],
  id: 'd1',
  name: 'Sales',
  version: 2,
  title: 'Sales',
  description: null,
  filters: { date: null, values: {} },
  elapsed_ms: 5,
  panels: [
    { id: 'sales', kind: 'bar', title: 'Sales by region', width: 6, height: 2, error: null, x: 'region', series: ['net'], columns: ['region', 'net'], kinds: { region: 'categorical', net: 'numeric' }, rows: [['EU', 10], ['US', 7]], click: CLICK },
    { id: 'kpi', kind: 'kpi', title: 'Total', width: 3, height: 2, error: null, value: 17, mobile: { order: 1 } },
    { id: 'note', kind: 'text', title: '', width: 12, height: 2, text: 'Read me', error: null, mobile: { hide: true } },
  ],
};

function Where() {
  const l = useLocation();
  return <p data-testid="where">{l.pathname + l.search}</p>;
}

function wrap(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Where />
        <Routes>
          <Route path="/workspaces/:wsId/dashboards" element={<Dashboards />} />
          <Route path="/workspaces/:wsId/dashboards/:dashboardId" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function apiError(status: number, data: unknown) {
  const config = { headers: {} } as InternalAxiosRequestConfig;
  return new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, { data, status, statusText: '', headers: {}, config });
}

beforeEach(() => {
  m.canWrite = true;
  m.get.mockReset().mockResolvedValue({ ...SUMMARY, spec: spec(PANELS), note: null });
  m.render.mockReset().mockResolvedValue(RESULT);
  m.list.mockReset().mockResolvedValue({ items: [SUMMARY], can_write: true, max_dashboards: 5, limits: { panels: 24, filters: 6 } });
  m.commentsList.mockReset().mockResolvedValue({ items: [], total: 0 });
  m.commentsCreate.mockReset().mockResolvedValue({});
  m.exportFn.mockReset().mockResolvedValue({ blob: new Blob(['x']), filename: 'sales.png' });
  m.saveBlob.mockReset();
  m.rows.mockReset().mockResolvedValue({ columns: ['region', 'amount'], kinds: { region: 'categorical', amount: 'numeric' }, rows: [['EU', 3]], matched_rows: 1, truncated: false });
  m.tplList.mockReset().mockResolvedValue({
    max_templates: 10,
    items: [
      { id: 'b1', builtin: true, name: { en: 'Sales overview', es: 'Resumen de ventas' }, description: { en: 'Totals and trend', es: 'Totales y tendencia' }, slots: [{ key: 'amount', kinds: ['numeric'], label: { en: 'Amount', es: 'Importe' } }, { key: 'day', kinds: ['datetime'], label: { en: 'Date', es: 'Fecha' } }], panels: [] },
      { id: 't1', builtin: false, name: { en: 'Team view', es: 'Vista del equipo' }, description: { en: '', es: '' }, slots: [], panels: [] },
    ],
  });
  m.tplCreate.mockReset().mockResolvedValue({ ...SUMMARY, id: 'd9', spec: spec([]), note: null });
  m.tplRemove.mockReset().mockResolvedValue(undefined);
  m.tplSave.mockReset().mockResolvedValue({});
  m.schemaCols.mockReset().mockResolvedValue({ columns: [{ name: 'total', kind: 'numeric', distinct: 5 }, { name: 'city', kind: 'categorical', distinct: 3 }, { name: 'placed', kind: 'datetime', distinct: 9 }] });
});

describe('cross filters', () => {
  it('clicking a mark filters the other panels, shows a chip, and a second click clears it', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^EU: 10/ }));
    await waitFor(() => expect(m.render).toHaveBeenLastCalledWith('d1', { cross: { region: { values: ['EU'], from: 'sales' } } }));
    const chips = await screen.findByRole('group', { name: 'Selected on the page' });
    expect(within(chips).getByText('region: EU')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^EU: 10/ }));
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Selected on the page' })).toBeNull());
    await waitFor(() => expect(m.render).toHaveBeenLastCalledWith('d1', {}));
  });

  it('removes one chip or all of them', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1?cross=' + encodeURIComponent('{"region":["EU"],"channel":["web"]}'));
    await screen.findByText('region: EU');
    expect(m.render).toHaveBeenLastCalledWith('d1', { cross: { region: { values: ['EU'] }, channel: { values: ['web'] } } });
    await user.click(screen.getByRole('button', { name: 'Remove the channel selection' }));
    await waitFor(() => expect(screen.queryByText('channel: web')).toBeNull());
    await user.click(screen.getByRole('button', { name: 'Clear all' }));
    await waitFor(() => expect(screen.queryByText('region: EU')).toBeNull());
    expect(screen.getByTestId('where').textContent).not.toContain('cross=');
  });
});

describe('drill', () => {
  const drillSpec = (drill: unknown) => spec([{ ...PANELS[0], on_click: 'drill', drill }]);
  const drillResult = (drill: unknown) => ({ ...RESULT, panels: [{ ...RESULT.panels[0], click: { column: 'region', action: 'drill', drill } }] });

  it('opens another dashboard with the clicked value as a cross filter', async () => {
    const user = userEvent.setup();
    const drill = { to: 'dashboard', dashboard_id: 'd2' };
    m.get.mockResolvedValue({ ...SUMMARY, spec: drillSpec(drill), note: null });
    m.render.mockResolvedValue(drillResult(drill));
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^US: 7/ }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/workspaces/w1/dashboards/d2?cross=' + encodeURIComponent('{"region":["US"]}')));
  });

  it('opens Explore on the data source with the value as a filter', async () => {
    const user = userEvent.setup();
    const drill = { to: 'explore' };
    m.get.mockResolvedValue({ ...SUMMARY, spec: drillSpec(drill), note: null });
    m.render.mockResolvedValue(drillResult(drill));
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^EU: 10/ }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/workspaces/w1/explore?dataset=ds1&filter=region%3AEU'));
  });

  it('shows the rows behind a mark in a table', async () => {
    const user = userEvent.setup();
    const drill = { to: 'rows' };
    m.get.mockResolvedValue({ ...SUMMARY, spec: drillSpec(drill), note: null });
    m.render.mockResolvedValue(drillResult(drill));
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^EU: 10/ }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByRole('columnheader', { name: 'amount' })).toBeInTheDocument();
    expect(m.rows).toHaveBeenCalledWith('d1', 'sales', { filters: {}, select: { region: ['EU'] }, limit: 100 });
    expect(within(dialog).getByRole('button', { name: 'Download CSV' })).toBeEnabled();
  });
});

describe('phone layout', () => {
  it('orders panels for a phone and folds hidden ones behind a toggle', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1');
    await screen.findByLabelText(/^Total: 17/);
    const cells = Array.from(document.querySelectorAll('[data-phone-rank]'));
    const byRank = [...cells].sort((a, b) => Number(a.getAttribute('data-phone-rank')) - Number(b.getAttribute('data-phone-rank')));
    expect(byRank.map((c) => c.querySelector('section')?.getAttribute('data-panel'))).toEqual(['kpi', 'sales', 'note']);
    expect(document.querySelector('[data-phone-hidden="true"]')?.className).toContain('max-md:hidden');
    const toggle = screen.getByRole('button', { name: 'Show 1 hidden panel' });
    await user.click(toggle);
    expect(document.querySelector('[data-phone-hidden="true"]')?.className).not.toContain('max-md:hidden');
  });

  it('the phone preview lays the panels out in one column', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1?edit=1');
    await screen.findByLabelText(/^Total: 17/);
    await user.click(screen.getByLabelText('Phone view'));
    expect(document.querySelector('[data-phone-preview="on"]')).not.toBeNull();
    expect(document.querySelector('[data-phone-preview="on"] .grid-cols-1')).not.toBeNull();
  });
});

describe('export', () => {
  it('downloads a PDF with the current filters and selections in the UI language', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^EU: 10/ }));
    await user.click(screen.getByRole('button', { name: 'Export' }));
    await user.click(screen.getByRole('menuitem', { name: 'PDF document' }));
    await waitFor(() => expect(m.saveBlob).toHaveBeenCalled());
    expect(m.exportFn).toHaveBeenCalledWith('d1', { format: 'pdf', filters: { cross: { region: { values: ['EU'], from: 'sales' } } }, version: 2, lang: 'en' });
    expect(m.saveBlob.mock.calls[0]?.[1]).toBe('sales.png');
  });

  it('shows the daily-cap error with its coded message', async () => {
    const user = userEvent.setup();
    m.exportFn.mockRejectedValue(apiError(429, { detail: 'cap', code: 'dashboard_export_limit_reached', params: { used: 50, cap: 50 } }));
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: 'Export' }));
    await user.click(screen.getByRole('menuitem', { name: 'PNG image' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This workspace already exported 50 of the 50 dashboards it may export per day. Try again tomorrow.');
    expect(m.saveBlob).not.toHaveBeenCalled();
  });
});

describe('comments and annotations', () => {
  it('shows a count badge on a panel with comments and opens that panel in the side panel', async () => {
    const user = userEvent.setup();
    m.commentsList.mockResolvedValue({
      total: 2,
      items: [
        { id: 'c1', target_type: 'dashboard', target_id: 'd1', anchor: 'panel:sales', author: { id: 'u', display_name: 'Ana', email: 'a@x' }, body: 'Check EU', created_at: '2026-12-01T10:00:00Z', edited_at: null, can_edit: true, can_delete: true },
        { id: 'c2', target_type: 'dashboard', target_id: 'd1', anchor: 'panel:sales@EU', author: null, body: 'Promo', created_at: '2026-12-01T11:00:00Z', edited_at: null, can_edit: false, can_delete: false },
      ],
    });
    wrap('/workspaces/w1/dashboards/d1');
    expect(await screen.findByTestId('comment-badge')).toHaveTextContent('2');
    // the annotation is drawn under the chart
    expect(await screen.findByLabelText('Notes on this panel')).toHaveTextContent('EU: Promo');
    await user.click(screen.getByRole('button', { name: /Comments on Sales by region/ }));
    const side = await screen.findByRole('complementary', { name: 'Comments' });
    expect(within(side).getByText('Check EU')).toBeInTheDocument();
    expect(within(side).getByText('On Sales by region at EU (note)')).toBeInTheDocument();
  });

  it('posts a comment anchored to the panel', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /Comments on Sales by region/ }));
    await user.type(await screen.findByLabelText('Write a comment'), 'Looks off');
    await user.click(screen.getByRole('button', { name: 'Post' }));
    await waitFor(() => expect(m.commentsCreate).toHaveBeenCalledWith('d1', 'Looks off', 'panel:sales'));
  });

  it('"Add note here" on a bar opens the composer anchored to that mark', async () => {
    const user = userEvent.setup();
    const noClick = { ...RESULT.panels[0], click: undefined };
    m.render.mockResolvedValue({ ...RESULT, panels: [noClick, ...RESULT.panels.slice(1)] });
    m.get.mockResolvedValue({ ...SUMMARY, spec: spec([{ ...PANELS[0], on_click: undefined }, ...PANELS.slice(1)]), note: null });
    wrap('/workspaces/w1/dashboards/d1');
    await user.click(await screen.findByRole('button', { name: /^EU: 10/ }));
    await user.type(await screen.findByLabelText('Write a comment'), 'Spike');
    expect(screen.getByText('Note on Sales by region at EU')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Post' }));
    await waitFor(() => expect(m.commentsCreate).toHaveBeenCalledWith('d1', 'Spike', 'panel:sales@EU'));
  });

  it('viewers can read comments but cannot add notes', async () => {
    m.canWrite = false;
    const noClick = { ...RESULT.panels[0], click: undefined };
    m.render.mockResolvedValue({ ...RESULT, panels: [noClick, ...RESULT.panels.slice(1)] });
    wrap('/workspaces/w1/dashboards/d1');
    await screen.findByLabelText(/^Total: 17/);
    expect(screen.queryByRole('button', { name: /^EU: 10/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Comments on Sales by region/ }));
    expect(await screen.findByText(/writing needs editor access/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Write a comment')).toBeNull();
  });
});

describe('templates', () => {
  it('maps the slots to columns of the chosen source and creates the dashboard', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards');
    await user.click(await screen.findByRole('button', { name: 'New from template' }));
    const dialog = await screen.findByRole('dialog', { name: 'New dashboard from a template' });
    await user.click(await within(dialog).findByRole('radio', { name: /Sales overview/ }));
    expect(within(dialog).getByLabelText('Title')).toHaveValue('Sales overview');
    await user.selectOptions(within(dialog).getByLabelText('Data source'), 'ds1');
    const amount = await within(dialog).findByLabelText('Amount');
    // only columns of a fitting kind are listed
    expect(within(amount).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose a column', 'total (number)']);
    const create = within(dialog).getByRole('button', { name: 'Create dashboard' });
    expect(create).toBeDisabled();
    await user.selectOptions(amount, 'total');
    await user.selectOptions(within(dialog).getByLabelText('Date'), 'placed');
    expect(create).toBeEnabled();
    await user.click(create);
    await waitFor(() => expect(m.tplCreate).toHaveBeenCalledWith('w1', { template_id: 'b1', data_source_id: 'ds1', mapping: { amount: 'total', day: 'placed' }, title: 'Sales overview' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/workspaces/w1/dashboards/d9'));
  });

  it('deletes a saved template but not a built-in one', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards');
    await user.click(await screen.findByRole('button', { name: 'New from template' }));
    const dialog = await screen.findByRole('dialog', { name: 'New dashboard from a template' });
    await within(dialog).findByRole('radio', { name: /Team view/ });
    expect(within(dialog).queryByRole('button', { name: 'Delete: Sales overview' })).toBeNull();
    await user.click(within(dialog).getByRole('button', { name: 'Delete: Team view' }));
    const confirm = await screen.findByRole('dialog', { name: 'Delete this template?' });
    await user.click(within(confirm).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.tplRemove).toHaveBeenCalledWith('w1', 't1'));
  });

  it('shows the template names in Spanish', async () => {
    const { i18n } = await import('@/i18n');
    await i18n.changeLanguage('es');
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards');
    await user.click(await screen.findByRole('button', { name: 'Nuevo desde plantilla' }));
    expect(await screen.findByRole('radio', { name: /Resumen de ventas/ })).toBeInTheDocument();
  });

  it('keeps a dashboard as a template from the editor', async () => {
    const user = userEvent.setup();
    wrap('/workspaces/w1/dashboards/d1?edit=1');
    await user.click(await screen.findByRole('button', { name: 'Save as template' }));
    const dialog = await screen.findByRole('dialog', { name: 'Save as template' });
    await user.click(within(dialog).getByRole('button', { name: 'Save template' }));
    await waitFor(() => expect(m.tplSave).toHaveBeenCalledWith('w1', { name: 'Sales', dashboard_id: 'd1' }));
  });
});
