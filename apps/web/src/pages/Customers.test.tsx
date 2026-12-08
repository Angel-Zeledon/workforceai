import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Customers } from './Customers';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  analyze: vi.fn(),
  build: vi.fn(),
  example: vi.fn(),
  exportCsv: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.list },
  customersApi: {
    analyze: m.analyze,
    build: m.build,
    example: m.example,
    exportCsv: m.exportCsv,
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: vi.fn() }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

const abc = {
  classes: [
    { class: 'A', items: 10, share_items: 0.2, revenue: 800, share_revenue: 0.8 },
    { class: 'B', items: 15, share_items: 0.3, revenue: 150, share_revenue: 0.15 },
    { class: 'C', items: 25, share_items: 0.5, revenue: 50, share_revenue: 0.05 },
  ],
  top: [{ id: 'C1', revenue: 300, class: 'A' }],
};

function analysis(findings: unknown[] = []) {
  return {
    mapping: { customer: 'cid', date: 'day', amount: 'total', order_id: null, product: null, channel: null },
    columns: ['cid', 'day', 'total'],
    kpis: {
      customers: 50,
      orders: 120,
      revenue: 1000,
      avg_order_value: 8.33,
      orders_per_customer: 2.4,
      repeat_rate: 0.4,
      top10_share: 0.5,
      first_date: '2026-01-01',
      last_date: '2026-11-30',
      history_days: 333,
      revenue_basis: 'net',
      guest_orders: 7,
      guest_revenue: 140,
    },
    findings,
    segments: [
      {
        segment: 'champions',
        customers: 5,
        share_customers: 0.1,
        revenue: 400,
        share_revenue: 0.4,
        avg_recency_days: 4,
        avg_orders: 6,
        avg_spend: 80,
      },
    ],
    abc: { customers: abc, products: null },
    cohorts: { months: [0, 1], rows: [] },
    watch_list: [
      { customer: 'C9', orders: 4, spent: 120, days_since_last: 90, usual_gap_days: 20, lapse_ratio: 4.5 },
    ],
    watch_total: 1,
    churn_days: 51,
    value_days: 365,
    churn_window: { days: 51, source: 'derived', suggested: 51, repeat_gaps: 400 },
    churn_mode: 'rhythm',
    rfm_cuts: { frequency_mode: 'bands', one_time_share: 0.62, frequency_bands: ['1', '2', '3', '4-5', '6+'] },
    value_outlook: {
      cutoff: '2025-11-30',
      days: 365,
      basis: 'revenue',
      segments: [{ segment: 'champions', customers: 4, bought_again: 0.75, avg_next: 210 }],
      deciles: [],
    },
  };
}

function renderPage(url = '/workspaces/ws-1/customers') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/customers" element={<Customers />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function analyseOrders() {
  const user = userEvent.setup();
  renderPage();
  await screen.findByRole('option', { name: 'orders.csv' });
  await user.selectOptions(screen.getByRole('combobox', { name: 'Orders dataset' }), 'ds-1');
  await user.click(screen.getByRole('button', { name: 'Analyse my customers' }));
  return user;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.list.mockResolvedValue([{ id: 'ds-1', name: 'orders.csv', kind: 'csv_upload' }]);
  m.analyze.mockResolvedValue(analysis([{ code: 'concentrated', severity: 'info', params: { share: 50 } }]));
});

describe('Customers', () => {
  it('analyses an orders file and shows numbers, findings, segments and the overdue list', async () => {
    const user = await analyseOrders();
    expect(await screen.findByText('120')).toBeInTheDocument();
    expect(screen.getByText('The top 10% of customers bring 50% of the revenue.')).toBeInTheDocument();
    expect(m.analyze).toHaveBeenCalledWith('ds-1', {
      mapping: undefined,
      churn_days: null,
      churn_mode: 'rhythm',
      value_days: 365,
    });
    expect(screen.getByText('Net revenue')).toBeInTheDocument();
    expect(screen.getByText(/7 guest orders with no id or e-mail/)).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: 'Segments' }));
    expect(screen.getByText(/Buy often, recently and spend more than most/)).toBeInTheDocument();
    expect(screen.getByText(/62% of customers ordered once/)).toBeInTheDocument();
    expect(screen.getByText('75%')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /Overdue/ }));
    expect(screen.getByText('C9')).toBeInTheDocument();
  });

  it('a link with a table, columns and tab analyses it once and opens that tab', async () => {
    renderPage('/workspaces/ws-1/customers?source=ds-1&tab=watch&customer=cid&date=day');
    expect(await screen.findByText('C9')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Overdue/ })).toHaveAttribute('aria-selected', 'true');
    expect(m.analyze).toHaveBeenCalledTimes(1);
    expect(m.analyze).toHaveBeenCalledWith('ds-1', expect.objectContaining({ mapping: { customer: 'cid', date: 'day' } }));
  });

  it('a link to a table that is not an orders table of this workspace analyses nothing', async () => {
    renderPage('/workspaces/ws-1/customers?source=other');
    await screen.findByRole('option', { name: 'orders.csv' });
    expect(m.analyze).not.toHaveBeenCalled();
  });

  it('builds the prediction pipelines and links to them', async () => {
    m.build.mockResolvedValue({
      project_id: 'p1',
      churn_pipeline_spec_id: 's1',
      value_pipeline_spec_id: 's2',
      churn_data_source_id: 'a',
      value_data_source_id: 'b',
      scoring_data_source_id: 'c',
      cutoff: '2026-08-31',
      churn_days: 90,
      value_days: 365,
      churn_rate: 0.42,
      training_rows: 300,
      scoring_rows: 350,
      cutoffs: ['2026-08-31', '2026-05-31'],
      data_until: '2026-11-30',
      inactive_not_scored: 25,
      auto_refresh: true,
      value_warnings: [
        {
          code: 'value_model_small',
          severity: 'warning',
          params: { days: 150, repeat: 80, min_days: 180, min_repeat: 200 },
        },
      ],
    });
    const user = await analyseOrders();
    await screen.findByText('120');
    await user.click(screen.getByRole('button', { name: 'Build prediction models' }));
    const link = await screen.findByRole('link', { name: 'Open the churn risk pipeline' });
    expect(link).toHaveAttribute('href', '/workspaces/ws-1/projects/p1/pipeline-studio/s1');
    expect(m.build).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({ lang: 'en', churn_days: null, churn_mode: 'rhythm', value_days: 365 }),
    );
    expect(screen.getByText(/25 customers are already inactive/)).toBeInTheDocument();
    expect(screen.getByText(/With 150 days of orders and 80 repeat customers it will be rough/)).toBeInTheDocument();
    expect(screen.getByText(/remade from your orders every time they refresh/)).toBeInTheDocument();
  });

  it('offers store connections and keeps a control group in the download', async () => {
    m.list.mockResolvedValue([
      { id: 'ds-1', name: 'orders.csv', kind: 'csv_upload' },
      { id: 'ds-2', name: 'Shop orders', kind: 'shopify' },
      { id: 'ds-3', name: 'Book.xlsx', kind: 'excel_upload' },
    ]);
    m.exportCsv.mockResolvedValue(new Blob(['x']));
    const user = await analyseOrders();
    expect(screen.getByRole('option', { name: 'Shop orders' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Book.xlsx' })).toBeNull();
    await screen.findByText('120');
    await user.click(screen.getByRole('tab', { name: /Overdue/ }));
    expect(screen.getByText(/not whom to give a discount/)).toBeInTheDocument();
    await user.selectOptions(screen.getByRole('combobox', { name: 'Control group' }), '10');
    await user.click(screen.getByRole('button', { name: 'Download the full list (CSV)' }));
    await waitFor(() =>
      expect(m.exportCsv).toHaveBeenCalledWith(
        'ds-1',
        expect.objectContaining({ kind: 'watch_list', control_percent: 10 }),
      ),
    );
  });

  it('starts the overdue list with a 10% control group and all customers with none', async () => {
    m.exportCsv.mockResolvedValue(new Blob(['x']));
    const user = await analyseOrders();
    await screen.findByText('120');
    await user.click(screen.getByRole('tab', { name: /Overdue/ }));
    expect(screen.getByRole('combobox', { name: 'Control group' })).toHaveValue('10');
    await user.click(screen.getByRole('button', { name: 'Download the full list (CSV)' }));
    await waitFor(() =>
      expect(m.exportCsv).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ kind: 'watch_list', control_percent: 10 }),
      ),
    );
    await user.click(screen.getByRole('tab', { name: 'Segments' }));
    expect(screen.getByRole('combobox', { name: 'Control group' })).toHaveValue('0');
    await user.click(screen.getByRole('button', { name: 'Download all customers (CSV)' }));
    await waitFor(() =>
      expect(m.exportCsv).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ kind: 'segments', control_percent: 0 }),
      ),
    );
  });

  it('sends "prices include tax" with the VAT rate for an uploaded file', async () => {
    const user = await analyseOrders();
    await screen.findByText('120');
    await user.click(screen.getByRole('button', { name: /More columns/ }));
    await user.click(screen.getByRole('checkbox', { name: 'Prices include tax (VAT)' }));
    await user.type(screen.getByRole('textbox', { name: 'VAT rate (%)' }), '21');
    const buttons = screen.getAllByRole('button', { name: 'Analyse my customers' });
    await user.click(buttons[buttons.length - 1]);
    await waitFor(() =>
      expect(m.analyze).toHaveBeenLastCalledWith(
        'ds-1',
        expect.objectContaining({ prices_include_tax: true, vat_rate: 21 }),
      ),
    );
  });

  it('does not offer to build when the history is too short', async () => {
    m.analyze.mockResolvedValue(
      analysis([{ code: 'short_history_blocker', severity: 'blocker', params: { days: 20, min: 60 } }]),
    );
    await analyseOrders();
    await screen.findByText('120');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Build prediction models' })).toBeDisabled(),
    );
  });

  it('hides the example button from read-only roles', async () => {
    m.canWrite.value = false;
    renderPage();
    await screen.findByRole('combobox', { name: 'Orders dataset' });
    expect(screen.queryByRole('button', { name: 'Try with an example shop' })).toBeNull();
  });
});
