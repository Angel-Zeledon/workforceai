import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { DriverDigest, DriversResult, DriversSchema } from '@/api/types';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { DriversPanel } from './DriversPanel';

const schemaMock = vi.fn();
const analyzeMock = vi.fn();
const narrateMock = vi.fn();
const listMock = vi.fn();
const runMock = vi.fn();
const metricsListMock = vi.fn();

vi.mock('@/api/metrics', () => ({
  metricsApi: { list: (ws: string, ds: string) => metricsListMock(ws, ds) },
}));

vi.mock('@/api/endpoints', () => ({
  driversApi: {
    schema: (id: string) => schemaMock(id),
    analyze: (id: string, c: unknown) => analyzeMock(id, c),
    narrate: (id: string, c: unknown) => narrateMock(id, c),
    listDigests: (ws: string, ds: string) => listMock(ws, ds),
    runDigest: (id: string) => runMock(id),
    patchDigest: vi.fn(),
    deleteDigest: vi.fn(),
    createDigest: vi.fn(),
  },
  predSchedulesApi: { recipients: vi.fn().mockResolvedValue({ items: [], max: 10 }) },
}));

const SCHEMA: DriversSchema = {
  columns: [
    { name: 'amount', kind: 'numeric', unique: 900 },
    { name: 'date', kind: 'datetime', unique: 90 },
    { name: 'region', kind: 'categorical', unique: 3, values: ['East', 'North', 'South'] },
  ],
  metrics: ['amount'],
  date_columns: ['date'],
  dimensions: ['region'],
  rows: 6000,
  llm_available: true,
  limits: { max_depth: 3, max_dimensions: 8, max_top: 50, aggs: ['sum', 'count'], units: ['week', 'month', 'quarter'] },
};

function result(over: Partial<DriversResult> = {}): DriversResult {
  return {
    analysis: {
      version: 1,
      metric: { label: 'Sales', agg: 'sum', column: 'amount' },
      date_column: 'date',
      baseline: { label: '2026-10', rows: 2000, equals: {} },
      current: { label: '2026-11', rows: 1990, equals: {} },
      totals: { baseline: 110000, current: 97000, change: -13000, pct_change: -0.118 },
      dimensions_used: ['region'],
      segments: [
        {
          conditions: [{ column: 'region', value: 'North' }],
          baseline: 40000,
          current: 28000,
          change: -12000,
          pct_change: -0.3,
          share_of_change: 0.92,
          support: 0.3,
          kind: 'moved',
        },
      ],
      waterfall: [
        { kind: 'start', label: '2026-10', value: 110000 },
        { kind: 'delta', label: 'region = North', value: -12000, segment: 0 },
        { kind: 'other', label: '', value: -1000 },
        { kind: 'end', label: '2026-11', value: 97000 },
      ],
      rows_considered: 3990,
      truncated: false,
      warnings: ['few_rows'],
    },
    narrative: {
      source: 'template',
      language: 'en',
      sentences: [
        { text: 'Sales fell by 13,000 (11.8%).', refs: ['totals'] },
        { text: 'region = North fell by 12,000.', refs: ['segment:0'] },
      ],
    },
    llm_fallback: null,
    ...over,
  };
}

function digest(over: Partial<DriverDigest> = {}): DriverDigest {
  return {
    id: 'dg-12345678',
    workspace_id: 'ws-1',
    data_source_id: 'ds-1',
    data_source_name: 'sales',
    name: 'Monday sales',
    enabled: true,
    config: {} as DriverDigest['config'],
    timetable: { frequency: 'weekly', weekday: 0, hour: 8, minute: 0 },
    timezone: 'Europe/Madrid',
    language: 'en',
    use_llm: false,
    delivery: {},
    latest: null,
    next_run_at: null,
    last_run_at: null,
    last_status: null,
    last_error_code: null,
    last_error_params: {},
    consecutive_failures: 0,
    created_at: null,
    created_by: 'u-1',
    ...over,
  };
}

function wrap({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

function renderPanel(canWrite = true) {
  return renderPseudo(<DriversPanel wsId="ws-1" dataSourceId="ds-1" canWrite={canWrite} />, { wrapper: wrap });
}

beforeEach(() => {
  vi.clearAllMocks();
  schemaMock.mockResolvedValue(SCHEMA);
  analyzeMock.mockResolvedValue(result());
  narrateMock.mockResolvedValue(result({ llm_fallback: 'no_llm' }));
  listMock.mockResolvedValue({ items: [], max: 10 });
  metricsListMock.mockResolvedValue({ items: [], can_write: true, can_approve: true });
});

describe('DriversPanel', () => {
  it('lists approved metric definitions and analyses the chosen one instead of a column', async () => {
    const spec = (aggregation: string, extra: object = {}) => ({
      name: 'x', synonyms: { en: [], es: [] }, description: null, aggregation, expression: null, column: null,
      numerator: null, denominator: null, filters: [], time_column: null, unit: 'money', currency: null, ...extra,
    });
    const def = (slug: string, name: string, status: string, s: object) => ({ id: slug, slug, name, status, spec: s });
    metricsListMock.mockResolvedValue({
      items: [
        def('net_sales', 'Net sales', 'approved', spec('sum', { expression: 'amount' })),
        def('orders', 'Orders', 'approved', spec('count')),
        def('customers', 'Customers', 'approved', spec('count_distinct', { column: 'c' })),
        def('draft_one', 'Draft metric', 'draft', spec('sum', { expression: 'amount' })),
      ],
      can_write: true,
      can_approve: false,
    });
    renderPanel();
    const picker = await screen.findByLabelText(pseudo('Defined metric'), { exact: false });
    const options = Array.from(picker.querySelectorAll('option')).map((o) => o.textContent);
    expect(options).toContain('Net sales');
    expect(options).toContain('Orders');
    expect(options).not.toContain('Customers'); // a count of different values cannot be broken down
    expect(options).not.toContain('Draft metric'); // only approved definitions
    await userEvent.selectOptions(picker, 'net_sales');
    await userEvent.click(screen.getByRole('button', { name: pseudo('Explain the change') }));
    expect(analyzeMock).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({ metric_definition: 'net_sales' }),
    );
  });

  it('explains the change with the sentences pointing at their table rows', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Explain the change') }));
    expect(await screen.findByText('Sales fell by 13,000 (11.8%).')).toBeInTheDocument();
    expect(analyzeMock).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({
        metric: { column: 'amount', agg: 'sum' },
        date_column: 'date',
        compare: { mode: 'last_period', unit: 'month' },
      }),
    );
    const source = screen.getByRole('link', { name: pseudo('Source: row 1 of the table') });
    expect(source).toHaveAttribute('href', '#drv-seg-1');
    expect(document.getElementById('drv-seg-1')).toHaveTextContent('region = North');
    expect(screen.getByText(pseudo('Automatic text'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('One side has very few rows: treat the result with care.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [/[\d.,+%-]+/, 'amount', 'date', 'region', 'East', 'North', 'South', /.*region = North.*/] });
  });

  it('lets writers rewrite with their AI and says why the text fell back', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Explain the change') }));
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Rewrite with my AI') }));
    await waitFor(() => expect(narrateMock).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(pseudo('No AI key is connected, so this is the automatic text.'))).toBeInTheDocument();
  });

  it('shows readers the analysis but no save or AI buttons', async () => {
    renderPanel(false);
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Explain the change') }));
    await screen.findByText('Sales fell by 13,000 (11.8%).');
    expect(screen.queryByRole('button', { name: pseudo('Rewrite with my AI') })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: pseudo('Save as a recurring summary') })).not.toBeInTheDocument();
  });

  it('starts on two groups when the table has no date column', async () => {
    schemaMock.mockResolvedValue({ ...SCHEMA, date_columns: [], llm_available: false });
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Explain the change') }));
    expect(analyzeMock).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({
        date_column: null,
        compare: {
          mode: 'custom',
          baseline: { equals: { region: 'East' } },
          current: { equals: { region: 'North' } },
        },
      }),
    );
  });

  it('states what the result is compared with and shows the revenue bridge and the rate and mix split', async () => {
    const base = result();
    analyzeMock.mockResolvedValue(
      result({
        analysis: {
          ...base.analysis,
          basis: { kind: 'year_ago', requested: 'auto' },
          seasonality: null,
          pvm: {
            baseline: 3100,
            current: 3020,
            change: -80,
            price: 120,
            volume: -300,
            mix: -300,
            new: 500,
            lost: -100,
            residual: 0,
            quantity_baseline: 220,
            quantity_current: 190,
            avg_price_baseline: 14.1,
            avg_price_current: 15.9,
            quantity_column: 'units',
            product_column: 'sku',
            products: [{ product: 'A', kind: 'moved', price: 120, volume_mix: 200, change: 320 }],
          },
          segments: [{ ...base.analysis.segments[0], rate_effect: 5, mix_effect: -17 }],
        },
      }),
    );
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Explain the change') }));
    expect(await screen.findByText(pseudo('Compared with the same period last year:'), { exact: false })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: pseudo('Price, volume and mix') })).toBeInTheDocument();
    expect(screen.getByText(pseudo('Product mix'))).toBeInTheDocument();
    expect(screen.getByText(pseudo('Not explained (no quantity)'))).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: pseudo('From its own value') })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: pseudo('From its weight') })).toBeInTheDocument();
  });

  it('lets the reader pick what to compare with', async () => {
    renderPanel();
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: /⟦Compare with⟧/ }), 'year_ago');
    await userEvent.click(screen.getByRole('button', { name: pseudo('Explain the change') }));
    expect(analyzeMock).toHaveBeenCalledWith(
      'ds-1',
      expect.objectContaining({ compare: { mode: 'last_period', unit: 'month', basis: 'year_ago' } }),
    );
  });

  it('lists saved summaries and runs one now', async () => {
    listMock.mockResolvedValue({ items: [digest({ latest: { ...result(), generated_at: '2026-12-07T08:00:00Z', trigger: 'schedule' } })], max: 10 });
    runMock.mockResolvedValue(digest());
    renderPanel();
    expect(await screen.findByText('Monday sales')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: pseudo('Run now') }));
    await waitFor(() => expect(runMock).toHaveBeenCalledWith('dg-12345678'));
    await userEvent.click(screen.getByRole('button', { name: /Monday sales/ }));
    expect(await screen.findByText('region = North fell by 12,000.')).toBeInTheDocument();
  });
});
