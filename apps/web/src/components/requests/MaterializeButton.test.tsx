import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { MaterializeButton } from './MaterializeButton';

const m = vi.hoisted(() => ({
  fromQuery: vi.fn(),
  fromPivot: vi.fn(),
  list: vi.fn(),
  run: vi.fn(),
  remove: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/requests', async (orig) => {
  const real = await orig<typeof import('@/api/requests')>();
  return {
    ...real,
    materializeApi: {
      fromQuery: m.fromQuery,
      fromPivot: m.fromPivot,
      list: m.list,
      run: m.run,
      remove: m.remove,
      takeOver: vi.fn(),
      schedule: vi.fn(),
    },
  };
});
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: false, role: 'data_scientist', isLoading: false }),
}));

const recipe = {
  id: 'mz1',
  name: 'Renewals kept',
  source: { kind: 'query', id: 'q1', name: 'Renewals' },
  data_source: { id: 'ds9', name: 'Renewals kept' },
  schedule: { frequency: 'daily', enabled: true, cron: '5 3 * * *', next_run_at: null },
  last: { at: '2026-12-10T03:05:00Z', status: 'unchanged', error: null, error_code: null, version: 2, rows: 120 },
};

function renderButton(kind: 'query' | 'pivot' = 'query') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <MaterializeButton wsId="ws-1" source={{ kind, id: 'q1', name: 'Renewals' }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.list.mockResolvedValue({ items: [recipe], usage: { used: 1, max: 10, max_rows: 50000 } });
});

describe('MaterializeButton', () => {
  it('fetches nothing until it is opened, then lists what was kept from the source', async () => {
    renderButton();
    expect(m.list).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Keep as dataset' }));
    expect(await screen.findByText('Renewals kept')).toBeInTheDocument();
    expect(m.list).toHaveBeenCalledWith('ws-1', { source_kind: 'query', source_id: 'q1' });
    expect(screen.getByText('No change: no new version')).toBeInTheDocument();
    expect(screen.getByText('1 of 10 datasets kept')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open dataset' })).toHaveAttribute('href', '/workspaces/ws-1/datasets/ds9');
  });

  it('keeps a query as a daily dataset and reports the version', async () => {
    m.fromQuery.mockResolvedValue({ ...recipe, outcome: { status: 'ok', version: 1, rows: 3, truncated: false, held_reason: null } });
    renderButton();
    await userEvent.click(screen.getByRole('button', { name: 'Keep as dataset' }));
    const dlg = await screen.findByRole('dialog');
    await userEvent.selectOptions(within(dlg).getByLabelText('Refresh'), 'daily');
    await userEvent.click(within(dlg).getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(m.fromQuery).toHaveBeenCalled());
    expect(m.fromQuery.mock.calls[0]![1]).toBe('q1');
    expect(m.fromQuery.mock.calls[0]![2]).toMatchObject({ name: 'Renewals', frequency: 'daily', run_now: true, hour: 3 });
    expect(await within(dlg).findByText('Version 1 written (3 rows).')).toBeInTheDocument();
  });

  it('uses the pivot endpoint for a pivot and warns when the result was cut', async () => {
    m.fromPivot.mockResolvedValue({ ...recipe, outcome: { status: 'ok', version: 1, rows: 50, truncated: true, held_reason: null } });
    renderButton('pivot');
    await userEvent.click(screen.getByRole('button', { name: 'Keep as dataset' }));
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(m.fromPivot).toHaveBeenCalled());
    expect(await screen.findByText(/The result was cut at the row limit/)).toBeInTheDocument();
  });

  it('runs a recipe again', async () => {
    m.run.mockResolvedValue({ ...recipe, outcome: { status: 'unchanged', version: 2, rows: 120, truncated: false, held_reason: null } });
    renderButton();
    await userEvent.click(screen.getByRole('button', { name: 'Keep as dataset' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Run now' }));
    await waitFor(() => expect(m.run).toHaveBeenCalledWith('ws-1', 'mz1'));
    expect(await screen.findByText(/Nothing changed since version 2/)).toBeInTheDocument();
  });

  it('is not offered to read-only roles', () => {
    m.canWrite.value = false;
    renderButton();
    expect(screen.queryByRole('button', { name: 'Keep as dataset' })).toBeNull();
  });
});
