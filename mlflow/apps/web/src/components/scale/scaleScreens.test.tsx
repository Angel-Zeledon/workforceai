import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { LargeDataCard } from './LargeDataCard';
import { ScalePrepareCard } from './ScalePrepareCard';
import { ScaleProfileCard } from './ScaleProfileCard';
import { PushdownBuilder, buildSpec } from './PushdownBuilder';

const m = vi.hoisted(() => ({
  source: vi.fn(),
  materialize: vi.fn(),
  remove: vi.fn(),
  samplePreview: vi.fn(),
  profile: vi.fn(),
  pushdownPreview: vi.fn(),
  trainingSample: vi.fn(),
  prepare: vi.fn(),
  register: vi.fn(),
  dataset: vi.fn(),
}));

vi.mock('@/api/scale', async (orig) => ({
  ...(await orig<typeof import('@/api/scale')>()),
  scaleApi: m,
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

const ready = {
  id: 's1', data_source_id: 'd1', origin: 'extract', status: 'ready', rows: 1000, columns: 2, partitions: 2,
  size_bytes: 1000, truncated: false, progress: null, error: null, memory: null,
};
const sourceInfo = { data_source_id: 'd1', kind: 'postgres', can_prepare: true, supports_pushdown: true, active: ready, copies: [ready], max_rows: 10, memory_budget_bytes: 1 };

beforeEach(() => vi.clearAllMocks());

describe('buildSpec', () => {
  it('drops empty parts and splits lists', () => {
    expect(buildSpec('a, b', [{ column: 'x', op: 'in', value: '1,2' }, { column: '', op: 'eq', value: '' }], 'a', [{ fn: 'count', column: '' }])).toEqual({
      columns: ['a', 'b'],
      filters: [{ column: 'x', op: 'in', value: ['1', '2'] }],
      group_by: ['a'],
      aggregations: [{ fn: 'count', column: '*' }],
    });
    expect(buildSpec('', [], '', [])).toEqual({});
  });
});

describe('ScaleProfileCard', () => {
  it('loads the statistics when opened and recomputes on demand', async () => {
    m.profile.mockResolvedValue({
      rows: 1000, partitions: 2, truncated: false, method: 'out_of_core', cached: true,
      columns: [{ name: 'age', type: 'number', count: 1000, missing: 10, missing_pct: 1, distinct: 50, distinct_exact: true, min: 1, max: 90, mean: 40 }],
    });
    render(wrap(<ScaleProfileCard datasetId="s1" />));
    await userEvent.click(screen.getByRole('button', { name: /show column statistics/i }));
    expect(await screen.findByText('age')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /recompute/i }));
    await waitFor(() => expect(m.profile).toHaveBeenCalledWith('s1', true));
  });
});

describe('PushdownBuilder', () => {
  it('previews the SQL and first rows of the chosen spec', async () => {
    m.pushdownPreview.mockResolvedValue({ sql: 'SELECT a FROM t', columns: ['a'], rows: [[1]], pushdown: {} });
    const onSpec = vi.fn();
    render(wrap(<PushdownBuilder dataSourceId="d1" onSpec={onSpec} />));
    await userEvent.type(screen.getByRole('textbox', { name: /columns to keep/i }), 'a');
    expect(onSpec).toHaveBeenLastCalledWith({ columns: ['a'] });
    await userEvent.click(screen.getByRole('button', { name: /preview the sql/i }));
    expect(await screen.findByTestId('pushdown-sql')).toHaveTextContent('SELECT a FROM t');
    expect(m.pushdownPreview).toHaveBeenCalledWith('d1', { columns: ['a'] });
  });
});

describe('LargeDataCard additions', () => {
  it('draws the training sample and says when it is ready', async () => {
    m.source.mockResolvedValue(sourceInfo);
    m.trainingSample.mockResolvedValue({ ready: true, job_id: null });
    render(wrap(<LargeDataCard dataSourceId="d1" canWrite target="y" task="classification" />));
    await userEvent.click(await screen.findByRole('button', { name: /draw the training sample/i }));
    expect(await screen.findByText(/sample is ready/i)).toBeInTheDocument();
    expect(m.trainingSample).toHaveBeenCalledWith('s1', { task: 'classification', target: 'y' });
  });

  it('prepares with the push-down spec when chosen', async () => {
    m.source.mockResolvedValue({ ...sourceInfo, active: null, copies: [] });
    m.materialize.mockResolvedValue({ ...ready, status: 'queued' });
    render(wrap(<LargeDataCard dataSourceId="d1" canWrite />));
    await userEvent.click(await screen.findByRole('checkbox'));
    await userEvent.type(screen.getByRole('textbox', { name: /columns to keep/i }), 'a');
    await userEvent.click(screen.getByRole('button', { name: /prepare for large data/i }));
    await waitFor(() => expect(m.materialize).toHaveBeenCalledWith('d1', 'fail', { columns: ['a'] }));
  });
});

describe('ScalePrepareCard', () => {
  const recipe = { version: 1 as const, target: null, inputs: [{ alias: 'a', data_source_id: 'd1' }], steps: [] };

  it('runs the recipe at scale, follows it and registers the result', async () => {
    m.source.mockResolvedValue(sourceInfo);
    m.prepare.mockResolvedValue({ ...ready, id: 'out1', status: 'queued' });
    m.dataset.mockResolvedValue({ ...ready, id: 'out1', status: 'ready', rows: 42 });
    m.register.mockResolvedValue({ id: 'ds9', name: 'Clean' });
    render(wrap(<ScalePrepareCard workspaceId="w1" recipe={recipe} canWrite complete />));
    await userEvent.type(await screen.findByRole('textbox'), 'Clean');
    await userEvent.click(screen.getByRole('button', { name: /^run at scale/i }));
    await waitFor(() => expect(m.prepare).toHaveBeenCalledWith('s1', { recipe, name: 'Clean' }));
    await userEvent.click(await screen.findByRole('button', { name: /register as a data source/i }));
    expect(m.register).toHaveBeenCalledWith('out1', 'Clean');
    expect(await screen.findByRole('link', { name: /open clean/i })).toHaveAttribute('href', '/workspaces/w1/datasets/ds9');
  });

  it('renders nothing when an input has no large copy', async () => {
    m.source.mockResolvedValue({ ...sourceInfo, active: null });
    const { container } = render(wrap(<ScalePrepareCard workspaceId="w1" recipe={recipe} canWrite complete />));
    await waitFor(() => expect(m.source).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
