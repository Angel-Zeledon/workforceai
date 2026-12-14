import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { en } from '@/i18n/resources';
import es from '@/i18n/locales/es/data.json';
import { LargeDataCard } from './LargeDataCard';
import { RunScaleBanner } from './RunScaleBanner';
import { PartitionedBatchCard } from './PartitionedBatchCard';

const m = vi.hoisted(() => ({
  source: vi.fn(),
  materialize: vi.fn(),
  remove: vi.fn(),
  samplePreview: vi.fn(),
  run: vi.fn(),
  fullFit: vi.fn(),
  batch: vi.fn(),
  partitions: vi.fn(),
  resume: vi.fn(),
  limits: vi.fn(),
  get: vi.fn(),
}));

vi.mock('@/api/scale', async (orig) => ({
  ...(await orig<typeof import('@/api/scale')>()),
  scaleApi: m,
}));
vi.mock('@/api/client', async (orig) => ({
  ...(await orig<typeof import('@/api/client')>()),
  api: { get: m.get },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

const ready = {
  id: 's1',
  data_source_id: 'd1',
  origin: 'extract',
  status: 'ready',
  rows: 3_000_000,
  columns: 12,
  partitions: 6,
  size_bytes: 400_000_000,
  truncated: false,
  progress: null,
  error: null,
  memory: { estimated_memory_bytes: 9_000_000_000, memory_budget_bytes: 4_000_000_000, fits_in_memory: false, row_bytes: 120 },
};

beforeEach(() => vi.clearAllMocks());

describe('LargeDataCard', () => {
  it('shows size, partitions and that the table does not fit in memory', async () => {
    m.source.mockResolvedValue({ data_source_id: 'd1', kind: 'postgres', can_prepare: true, supports_pushdown: true, active: ready, copies: [ready], max_rows: 2_000_000, memory_budget_bytes: 4e9 });
    render(wrap(<LargeDataCard dataSourceId="d1" canWrite />));
    expect(await screen.findByText(/does not fit in memory/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /prepare again/i })).toBeInTheDocument();
  });

  it('prepares a source for large data with the chosen on-cap behaviour', async () => {
    m.source.mockResolvedValue({ data_source_id: 'd1', kind: 'postgres', can_prepare: true, supports_pushdown: false, active: null, copies: [], max_rows: 2_000_000, memory_budget_bytes: 4e9 });
    m.materialize.mockResolvedValue({ ...ready, status: 'queued' });
    render(wrap(<LargeDataCard dataSourceId="d1" canWrite />));
    await userEvent.selectOptions(await screen.findByRole('combobox'), 'truncate');
    await userEvent.click(screen.getByRole('button', { name: /prepare for large data/i }));
    await waitFor(() => expect(m.materialize).toHaveBeenCalledWith('d1', 'truncate'));
  });

  it('hides the actions from a viewer and renders nothing for sources that cannot be prepared', async () => {
    m.source.mockResolvedValue({ data_source_id: 'd1', kind: 'postgres', can_prepare: true, supports_pushdown: false, active: null, copies: [], max_rows: 10, memory_budget_bytes: 1 });
    const { container, unmount } = render(wrap(<LargeDataCard dataSourceId="d1" canWrite={false} />));
    await screen.findByText(/prepare it for large data/i);
    expect(screen.queryByRole('button', { name: /prepare for large data/i })).toBeNull();
    unmount();
    m.source.mockResolvedValue({ data_source_id: 'd1', kind: 'images', can_prepare: false, supports_pushdown: false, active: null, copies: [], max_rows: 10, memory_budget_bytes: 1 });
    const second = render(wrap(<LargeDataCard dataSourceId="d2" canWrite />));
    await waitFor(() => expect(m.source).toHaveBeenCalledTimes(2));
    expect(second.container).toBeEmptyDOMElement();
    expect(container).toBeDefined();
  });
});

describe('RunScaleBanner', () => {
  const info = {
    large_data: true,
    sample: { strategy: 'stratified', sample_rows: 200_000, total_rows: 48_000_000, dataset_id: 's1' },
    full_data_models: [{ model_id: 'xgboost', method: 'xgboost_external', available: true }],
  };

  it('says how many rows the run used and refits the best trial on all rows', async () => {
    m.run.mockResolvedValue(info);
    m.fullFit.mockResolvedValue({ status: 'queued' });
    render(wrap(<RunScaleBanner runId="r1" bestTrial={{ id: 't1', model_id: 'xgboost' }} canEdit />));
    expect(await screen.findByText(/200,000 of 48,000,000 rows/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^refit on all rows/i }));
    await waitFor(() => expect(m.fullFit).toHaveBeenCalledWith('r1', 't1'));
  });

  it('says so when the algorithm only learns from the sample, and renders nothing for normal runs', async () => {
    m.run.mockResolvedValue(info);
    const { unmount } = render(wrap(<RunScaleBanner runId="r1" bestTrial={{ id: 't1', model_id: 'rf' }} canEdit />));
    expect(await screen.findByText(/sample only/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /refit on all rows/i })).toBeNull();
    unmount();
    m.run.mockResolvedValue({ large_data: false });
    const { container } = render(wrap(<RunScaleBanner runId="r2" canEdit />));
    await waitFor(() => expect(m.run).toHaveBeenCalledWith('r2'));
    expect(container).toBeEmptyDOMElement();
  });
});

describe('PartitionedBatchCard', () => {
  it('starts a partitioned batch, shows progress and resumes failed partitions', async () => {
    m.get.mockResolvedValue({ data: [{ id: 'd1', name: 'orders', kind: 'postgres' }] });
    m.batch.mockResolvedValue({ id: 'b1' });
    m.partitions.mockResolvedValue({
      batch_id: 'b1',
      status: 'running',
      progress: { partitions: 4, succeeded: 2, failed: 1, running: 0, queued: 1, rows: 4000, rows_scored: 2000, pct: 50 },
      partitions: [],
      output_dataset_id: null,
    });
    m.resume.mockResolvedValue({});
    render(wrap(<PartitionedBatchCard deploymentId="dep1" workspaceId="w1" active canWrite />));
    const picker = await screen.findByRole('combobox');
    await waitFor(() => expect(picker.querySelector('option[value="d1"]')).not.toBeNull()); // sources load after the box renders
    await userEvent.selectOptions(picker, 'd1');
    await userEvent.click(screen.getByRole('button', { name: /score in partitions/i }));
    await waitFor(() => expect(m.batch).toHaveBeenCalledWith('dep1', { data_source_id: 'd1' }));
    expect(await screen.findByText(/2 of 4 partitions scored/)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '50');
    await userEvent.click(screen.getByRole('button', { name: /resume/i }));
    await waitFor(() => expect(m.resume).toHaveBeenCalledWith('b1'));
  });

  it('renders nothing for a read-only member', () => {
    m.get.mockResolvedValue({ data: [] });
    const { container } = render(wrap(<PartitionedBatchCard deploymentId="d" workspaceId="w" active canWrite={false} />));
    expect(container).toBeEmptyDOMElement();
  });
});

describe('scale copy', () => {
  it('has the same keys in English and Spanish, and short help entries', () => {
    const flat = (o: unknown, p = ''): string[] =>
      o && typeof o === 'object' ? Object.entries(o).flatMap(([k, v]) => flat(v, `${p}${k}.`)) : [p];
    expect(flat(es.scale).sort()).toEqual(flat(en.data.scale).sort());
    const help = en.help.data as Record<string, { title: string; body: string; example?: string }>;
    for (const id of ['scaleOutOfCore', 'scalePartition', 'scaleMemory', 'scaleStratified', 'scaleTimeSample', 'scalePushdown', 'scaleFullRefit']) {
      expect(help[id], id).toBeTruthy();
      expect(help[id]!.body.length, id).toBeLessThanOrEqual(320);
    }
  });
});
