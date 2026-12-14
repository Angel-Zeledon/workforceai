import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/metrics', () => ({
  metricsApi: { list: vi.fn(), get: vi.fn(), create: vi.fn(), update: vi.fn(), approve: vi.fn(), remove: vi.fn(), suggest: vi.fn() },
}));
vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: vi.fn() },
  askDataApi: { schema: vi.fn() },
}));

import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import { metricsApi } from '@/api/metrics';
import type { MetricDefinition, MetricSpec } from '@/api/metrics';
import { MetricDefinitions, formToSpec, parseFilterValue, specToForm } from '@/pages/MetricDefinitions';

const spec = (over: Partial<MetricSpec> = {}): MetricSpec => ({
  name: 'Net sales',
  synonyms: { en: ['sales'], es: ['ventas'] },
  description: 'Paid orders without tax',
  aggregation: 'sum',
  expression: 'total_price - coalesce(total_tax, 0)',
  column: null,
  numerator: null,
  denominator: null,
  filters: [{ column: 'status', op: 'not_in', value: ['cancelled', 'refunded'] }],
  time_column: 'created_at',
  unit: 'money',
  currency: 'EUR',
  ...over,
});

const def = (over: Partial<MetricDefinition> = {}): MetricDefinition => ({
  id: 'm1',
  workspace_id: 'ws-1',
  data_source_id: 'ds-1',
  slug: 'net_sales',
  name: 'Net sales',
  status: 'approved',
  approved_version: 2,
  latest_version: 2,
  has_pending_draft: false,
  seeded: false,
  owner: { id: 'u1', name: 'Ana' },
  approved_by: 'Ana',
  approved_at: '2026-12-08T10:00:00Z',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-08T10:00:00Z',
  spec: spec(),
  formula_text: 'sum of total_price - coalesce(total_tax, 0) where status not_in cancelled, refunded',
  ...over,
});

const list = vi.mocked(metricsApi.list);

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/metrics']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/metrics" element={<MetricDefinitions />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(dataSourcesApi.list).mockResolvedValue([{ id: 'ds-1', name: 'orders.csv' }] as never);
  vi.mocked(askDataApi.schema).mockResolvedValue({
    columns: [
      { name: 'total_price', kind: 'numeric' },
      { name: 'status', kind: 'categorical' },
      { name: 'created_at', kind: 'datetime' },
    ],
  } as never);
  vi.mocked(metricsApi.suggest).mockResolvedValue({ created: [], skipped: [] });
});

describe('<MetricDefinitions>', () => {
  it('lists definitions with their status, formula and who approved them', async () => {
    list.mockResolvedValue({
      items: [def(), def({ id: 'm2', slug: 'orders', name: 'Orders', status: 'draft', approved_version: null, approved_by: null, seeded: true })],
      can_write: true,
      can_approve: false,
    });
    setup();
    expect(await screen.findByText('Approved v2')).toBeInTheDocument();
    expect(screen.getAllByText('Draft').length).toBeGreaterThan(0);
    expect(screen.getByText(/approved by Ana/)).toBeInTheDocument();
    expect(screen.getByText('Suggested')).toBeInTheDocument();
    // A writer who is not an admin cannot approve, and is told why.
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.getByText(/Only a workspace owner or admin can approve it/)).toBeInTheDocument();
  });

  it('lets an admin approve a draft', async () => {
    list.mockResolvedValue({
      items: [def({ status: 'draft', approved_version: null, approved_by: null })],
      can_write: true,
      can_approve: true,
    });
    vi.mocked(metricsApi.approve).mockResolvedValue(def());
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(metricsApi.approve).toHaveBeenCalledWith('m1'));
  });

  it('drafts the usual metrics once when a data source has none', async () => {
    list.mockResolvedValue({ items: [], can_write: true, can_approve: true });
    vi.mocked(metricsApi.suggest).mockResolvedValue({ created: [def({ status: 'draft' }), def({ id: 'm3' })], skipped: [] });
    setup();
    await waitFor(() => expect(metricsApi.suggest).toHaveBeenCalledWith('ds-1'));
    expect(await screen.findByText(/We drafted 2 metrics from your columns/)).toBeInTheDocument();
    expect(metricsApi.suggest).toHaveBeenCalledTimes(1);
  });

  it('readers see the list without any buttons to change it', async () => {
    list.mockResolvedValue({ items: [def()], can_write: false, can_approve: false });
    setup();
    await screen.findByText('Approved v2');
    expect(screen.queryByRole('button', { name: 'New metric' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(metricsApi.suggest).not.toHaveBeenCalled();
  });

  it('creates a metric from the form', async () => {
    list.mockResolvedValue({ items: [def()], can_write: true, can_approve: true });
    vi.mocked(metricsApi.create).mockResolvedValue(def({ id: 'm9' }));
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'New metric' }));
    await userEvent.type(await screen.findByLabelText('Name'), 'Gross sales');
    await userEvent.type(screen.getByLabelText(/^Column or formula/), 'total_price');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(metricsApi.create).toHaveBeenCalled());
    const [ws, ds, body] = vi.mocked(metricsApi.create).mock.calls[0];
    expect([ws, ds]).toEqual(['ws-1', 'ds-1']);
    expect(body).toMatchObject({ name: 'Gross sales', aggregation: 'sum', expression: 'total_price', filters: [] });
  });
});

describe('form helpers', () => {
  it('round-trips a spec through the form', () => {
    const s = spec();
    const out = formToSpec(specToForm(s));
    expect(out).toMatchObject({
      name: 'Net sales',
      synonyms: { en: ['sales'], es: ['ventas'] },
      expression: 'total_price - coalesce(total_tax, 0)',
      filters: [{ column: 'status', op: 'not_in', value: ['cancelled', 'refunded'] }],
      time_column: 'created_at',
      currency: 'EUR',
    });
  });

  it('types filter values and leaves out the parts a kind of metric does not use', () => {
    expect(parseFilterValue('eq', 'true')).toBe(true);
    expect(parseFilterValue('gt', '12.5')).toBe(12.5);
    expect(parseFilterValue('in', 'a, 2, false')).toEqual(['a', 2, false]);
    expect(parseFilterValue('is_null', 'x')).toBeUndefined();
    const ratio = formToSpec({ ...specToForm(spec()), aggregation: 'ratio', numerator: 'net_sales', denominator: 'orders' });
    expect(ratio).toMatchObject({ expression: null, column: null, filters: [], numerator: 'net_sales' });
    const count = formToSpec({ ...specToForm(spec()), aggregation: 'count', unit: 'count' });
    expect(count).toMatchObject({ expression: null, currency: null });
  });
});
