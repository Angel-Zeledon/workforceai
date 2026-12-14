import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/transforms', async (orig) => {
  const real = await orig<typeof import('@/api/transforms')>();
  const make = (names: string[]) => Object.fromEntries(names.map((n) => [n, vi.fn()]));
  return {
    ...real,
    transformsApi: make(['models', 'model', 'createModel', 'updateModel', 'deleteModel', 'versions', 'testModel', 'preview', 'dag', 'docs', 'usage', 'runs', 'run', 'startRun', 'cancelRun', 'startBackfill', 'backfills', 'backfill', 'cancelBackfill']),
    contractsApi: make(['get', 'put', 'remove', 'check', 'checks', 'schedule', 'suggest', 'list', 'freshness']),
    syncApi: make(['get', 'put', 'reset', 'refreshFull']),
  };
});
vi.mock('@/api/endpoints', async (orig) => {
  const real = await orig<typeof import('@/api/endpoints')>();
  return { ...real, connectionsApi: { ...real.connectionsApi, list: vi.fn().mockResolvedValue([{ id: 'c1', name: 'Warehouse' }]) } };
});
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true, role: 'admin', isLoading: false }) }));

import { contractsApi, syncApi, transformsApi } from '@/api/transforms';
import { DataContractCard, buildSpec } from '@/components/contracts/DataContractCard';
import { DataSyncCard } from '@/components/contracts/DataSyncCard';
import { layout } from '@/components/transforms/DagTab';
import { FreshnessPill } from '@/components/transforms/FreshnessPill';
import { notesText, parseNotes, splitList } from '@/components/transforms/ModelsTab';
import { Transforms } from '@/pages/Transforms';

const m = (api: unknown) => api as Record<string, ReturnType<typeof vi.fn>>;
const T = m(transformsApi);
const C = m(contractsApi);
const S = m(syncApi);

const model = (over: Record<string, unknown> = {}) => ({
  id: 'm1', name: 'sales_by_city', description: 'Totals', materialize: 'table', engine: 'auto', unique_key: [], incremental_column: null,
  connection_id: null, write_to: null, tags: [], freshness_sla_hours: 24, enabled: true, latest_version: 2, data_source_id: 'ds1',
  deps: { data: ['orders'], models: [] }, tests_count: 1, last_run_at: null, last_status: 'succeeded', last_rows: 1200,
  last_dataset_version: 3, last_success_at: null, freshness: { status: 'fresh', age_hours: 2, sla_hours: 24 },
  sql: 'SELECT 1', tests: [], column_docs: {}, ...over,
});

function setup(ui: ReactNode, url = '/workspaces/ws-1/transforms') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/transforms" element={ui} />
          <Route path="*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  T.models.mockResolvedValue([model()]);
  T.usage.mockResolvedValue({ models: 1, models_max: 10, runs_today: 0, runs_per_day_max: 50, backfill_partitions_max: 31 });
  T.runs.mockResolvedValue([]);
});

describe('pure helpers', () => {
  it('lays the DAG out in columns by layer, inputs first', () => {
    const nodes = [
      { id: 'data:raw', kind: 'data' as const, name: 'raw', layer: -1 },
      { id: 'model:a', kind: 'model' as const, name: 'a', layer: 0 },
      { id: 'model:b', kind: 'model' as const, name: 'b', layer: 1 },
      { id: 'model:c', kind: 'model' as const, name: 'c', layer: 1 },
    ];
    const g = layout(nodes);
    const x = Object.fromEntries(g.placed.map((n) => [n.id, n.x]));
    expect(x['data:raw']).toBe(0);
    expect(x['model:a']).toBeGreaterThan(x['data:raw']);
    expect(x['model:b']).toBe(x['model:c']);
    const ys = g.placed.filter((n) => n.layer === 1).map((n) => n.y);
    expect(new Set(ys).size).toBe(2);
    expect(g.width).toBeGreaterThan(0);
  });

  it('parses column notes and lists', () => {
    expect(parseNotes('id: the key\nname: who: the person\nbroken')).toEqual({ id: 'the key', name: 'who: the person' });
    expect(notesText({ id: 'the key' })).toBe('id: the key');
    expect(splitList(' a, b ,,c ')).toEqual(['a', 'b', 'c']);
  });

  it('builds a contract document leaving empty fields out', () => {
    const spec = buildSpec({ minRows: '10', maxRows: '', change: '25', sla: '6', maxAge: '', dateColumn: '', columns: '[{"name":"id","dtype":"int"}]' });
    expect(spec).toEqual({ min_rows: 10, max_row_change_pct: 25, freshness_sla_hours: 6, columns: [{ name: 'id', dtype: 'int' }] });
    expect(() => buildSpec({ minRows: '', maxRows: '', change: '', sla: '', maxAge: '', dateColumn: '', columns: 'nope' })).toThrow();
  });
});

describe('FreshnessPill', () => {
  it('shows fresh and stale with the age in the title', () => {
    const { rerender } = render(<FreshnessPill value={{ status: 'fresh', age_hours: 2, sla_hours: 24 }} />);
    expect(screen.getByText('Fresh')).toHaveAttribute('title', expect.stringContaining('2'));
    rerender(<FreshnessPill value={{ status: 'stale', age_hours: 30, sla_hours: 24 }} />);
    expect(screen.getByText('Stale')).toBeInTheDocument();
  });
});

describe('Transforms page', () => {
  it('lists the models with their kind, reads and freshness', async () => {
    setup(<Transforms />);
    expect(await screen.findByRole('button', { name: 'sales_by_city' })).toBeInTheDocument();
    expect(screen.getByText('orders')).toBeInTheDocument();
    expect(screen.getByText('Fresh')).toBeInTheDocument();
    expect(screen.getByText(/1 models \(limit: 10\)/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThan(0); // (?) next to the headings
  });

  it('opens the editor, previews, and saves a new version', async () => {
    const user = userEvent.setup();
    T.model.mockResolvedValue(model());
    T.versions.mockResolvedValue([{ id: 'v2', version: 2, sql: 'SELECT 1', sql_hash: 'x', note: null, created_at: '2026-12-01T10:00:00Z', config: {} }, { id: 'v1', version: 1, sql: 'SELECT 0', sql_hash: 'y', note: 'first', created_at: '2026-11-30T10:00:00Z', config: {} }]);
    T.preview.mockResolvedValue({ engine: 'duckdb', compiled_sql: 'SELECT 1 AS n', columns: [{ name: 'n', dtype: 'int64' }], rows: [{ n: 1 }] });
    T.updateModel.mockResolvedValue(model({ latest_version: 3 }));
    setup(<Transforms />);
    await user.click(await screen.findByRole('button', { name: 'sales_by_city' }));
    expect(await screen.findByLabelText('SQL')).toHaveValue('SELECT 1');
    await user.click(screen.getByRole('button', { name: 'Preview 100 rows' }));
    expect(await screen.findByText('1 rows shown · engine: duckdb')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Use this SQL' }));
    expect(screen.getByLabelText('SQL')).toHaveValue('SELECT 0');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(T.updateModel).toHaveBeenCalled());
    expect(T.updateModel.mock.calls[0]![0]).toBe('m1');
    expect(T.updateModel.mock.calls[0]![1]).toMatchObject({ sql: 'SELECT 0', materialize: 'table' });
  });

  it('draws the DAG and the runs tab, and starts a run', async () => {
    const user = userEvent.setup();
    T.dag.mockResolvedValue({
      nodes: [{ id: 'data:orders', kind: 'data', name: 'orders', layer: -1 }, { id: 'model:sales_by_city', kind: 'model', name: 'sales_by_city', layer: 0, materialize: 'table', last_status: 'succeeded' }],
      edges: [{ from: 'data:orders', to: 'model:sales_by_city' }], order: ['sales_by_city'], layers: [['sales_by_city']], missing: [], problem: null,
    });
    setup(<Transforms />, '/workspaces/ws-1/transforms?tab=dag');
    expect(await screen.findByTestId('dag-node-model:sales_by_city')).toBeInTheDocument();
    expect(screen.getByTestId('dag-node-data:orders')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Runs' }));
    T.startRun.mockResolvedValue({ id: 'r1', status: 'queued' });
    T.run.mockResolvedValue({ id: 'r1', status: 'succeeded', plan: ['sales_by_city'], trigger: 'manual', models: [{ id: 'mr1', model_name: 'sales_by_city', status: 'succeeded', rows_in: 4, rows_added: 3, rows_out: 3, dataset_version: 1, engine: 'duckdb', duration_ms: 12.3, error_code: null, error: null, error_params: null, attempts: 1, tests: [] }] });
    await user.type(await screen.findByLabelText('Models (empty = all)'), 'sales_by_city');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(T.startRun).toHaveBeenCalled());
    expect(T.startRun.mock.calls[0]![1]).toMatchObject({ models: ['sales_by_city'], tests: true, upstream: false });
  });

  it('starts a backfill and shows the partitions', async () => {
    const user = userEvent.setup();
    T.startBackfill.mockResolvedValue({ id: 'b1' });
    T.backfill.mockResolvedValue({
      id: 'b1', status: 'running', total: 2, counts: { succeeded: 1, failed: 0 }, start: '2025-01-01', end: '2025-01-02', granularity: 'day',
      partitions: [{ key: '2025-01-01', start: '2025-01-01', end: '2025-01-02', status: 'succeeded', attempts: 1, run_id: 'r1' }, { key: '2025-01-02', start: '2025-01-02', end: '2025-01-03', status: 'running', attempts: 2, run_id: 'r2' }],
    });
    setup(<Transforms />, '/workspaces/ws-1/transforms?tab=runs');
    await user.click(await screen.findByRole('button', { name: 'Backfill by date…' }));
    await user.type(screen.getByLabelText('First day'), '2025-01-01');
    await user.type(screen.getByLabelText('Last day (included)'), '2025-01-02');
    await user.type(screen.getByLabelText('Models'), 'sales_by_city');
    await user.click(screen.getByRole('button', { name: 'Start backfill' }));
    await waitFor(() => expect(T.startBackfill).toHaveBeenCalled());
    expect(T.startBackfill.mock.calls[0]![1]).toMatchObject({ start: '2025-01-01', end: '2025-01-02', granularity: 'day', selection: { models: ['sales_by_city'] } });
    expect(await screen.findByText('1 of 2 partitions done')).toBeInTheDocument();
    expect(screen.getByText(/Running ×2/)).toBeInTheDocument();
  });

  it('shows freshness and contract status per dataset', async () => {
    C.freshness.mockResolvedValue([
      { data_source_id: 'd1', name: 'orders', status: 'stale', age_hours: 30, sla_hours: 6, as_of: '2026-12-12T00:00:00Z', contract_status: 'breached', has_contract: true },
      { data_source_id: 'd2', name: 'plain', status: 'no_sla', age_hours: 1, sla_hours: null, as_of: null, contract_status: null, has_contract: false },
    ]);
    C.list.mockResolvedValue([{ id: 'c1' }]);
    setup(<Transforms />, '/workspaces/ws-1/transforms?tab=contracts');
    expect(await screen.findByRole('link', { name: 'orders' })).toHaveAttribute('href', '/workspaces/ws-1/datasets/d1');
    expect(screen.getByText('Stale')).toBeInTheDocument();
    expect(screen.getByText('Breached')).toBeInTheDocument();
    expect(screen.getByText('No contract')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('1 datasets need attention.');
  });
});

describe('dataset cards', () => {
  it('stores a contract from the form and runs a check', async () => {
    const user = userEvent.setup();
    C.get.mockResolvedValue({ contract: null, freshness: { status: 'fresh', age_hours: 1, sla_hours: null, as_of: null } });
    C.put.mockResolvedValue({ id: 'c1' });
    C.suggest.mockResolvedValue({ advisory: true, rows: 10, spec: { min_rows: 5, freshness_sla_hours: 24, columns: [{ name: 'id', dtype: 'int', nullable: false }] } });
    setup(<DataContractCard dataSourceId="d1" canWrite />);
    await user.click(await screen.findByRole('button', { name: 'Suggest from the data' }));
    await waitFor(() => expect(screen.getByLabelText('Minimum rows')).toHaveValue('5'));
    expect(C.put).not.toHaveBeenCalled(); // a proposal is never stored on its own
    await user.click(screen.getByRole('button', { name: 'Create contract' }));
    await waitFor(() => expect(C.put).toHaveBeenCalled());
    expect(C.put.mock.calls[0]![0]).toBe('d1');
    expect(C.put.mock.calls[0]![1].spec).toMatchObject({ min_rows: 5, freshness_sla_hours: 24 });
  });

  it('lists the violations of a breached contract', async () => {
    C.get.mockResolvedValue({
      contract: {
        id: 'c1', spec: { min_rows: 10 }, enabled: true, check_on_refresh: true, alerts: { webhook: true, email: false }, last_status: 'breached',
        last_checked_at: '2026-12-13T10:00:00Z', last_violations: [{ code: 'contract_too_few_rows', column: null, severity: 'error', count: 3, message: 'The data has 3 rows but the contract needs at least 10.' }],
        breach_since: '2026-12-13T09:00:00Z', breach_checks: 2, freshness: null, schedule: { frequency: 'off', next_run_at: null, last_status: null },
      },
      freshness: { status: 'stale', age_hours: 30, sla_hours: 24, as_of: null },
    });
    C.checks.mockResolvedValue([{ id: 'k1', status: 'breached', trigger: 'refresh', rows: 3, age_hours: 1, dataset_version: 1, violations: [{}], alerted: true, created_at: '2026-12-13T10:00:00Z' }]);
    setup(<DataContractCard dataSourceId="d1" canWrite />);
    expect(await screen.findByText(/needs at least 10/)).toBeInTheDocument();
    expect(screen.getAllByText('Breached').length).toBeGreaterThan(0);
    expect(await screen.findByText('after refresh')).toBeInTheDocument();
  });

  it('configures an incremental sync, and is hidden for sources that cannot sync', async () => {
    const user = userEvent.setup();
    S.get.mockResolvedValue({ supported: true, sync: { mode: 'full' }, state: null });
    S.put.mockResolvedValue({ supported: true, sync: { mode: 'incremental' }, state: null });
    setup(<DataSyncCard dataSourceId="d1" canWrite />);
    await user.selectOptions(await screen.findByLabelText('Mode'), 'incremental');
    await user.type(screen.getByLabelText('Cursor column'), 'updated_at');
    await user.type(screen.getByLabelText('Key columns'), 'id');
    await user.click(screen.getByRole('button', { name: 'Save sync settings' }));
    await waitFor(() => expect(S.put).toHaveBeenCalledWith('d1', { mode: 'incremental', cursor_column: 'updated_at', keys: ['id'] }));
  });

  it('renders nothing for a source that cannot sync incrementally', async () => {
    S.get.mockResolvedValue({ supported: false, sync: { mode: 'full' }, state: null });
    setup(<DataSyncCard dataSourceId="d2" canWrite />);
    await waitFor(() => expect(S.get).toHaveBeenCalled());
    expect(screen.queryByText('Incremental sync')).not.toBeInTheDocument();
  });
});
