import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TableViewer } from './TableViewer';

const table = vi.fn();
const rawBlob = vi.fn();
vi.mock('@/api/trackingBoards', () => ({ trackingBoardsApi: { table: (...a: unknown[]) => table(...a) } }));
vi.mock('@/api/tracking', () => ({ trackingV2Api: { rawBlob: (...a: unknown[]) => rawBlob(...a) } }));

const page = (rows: unknown[][], matched = rows.length, total = matched) => ({
  columns: ['name', 'score'],
  rows,
  matched,
  total,
  offset: 0,
});

function renderViewer() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TableViewer runId="r1" path="tables/t.json" />
    </QueryClientProvider>,
  );
}

describe('TableViewer', () => {
  beforeEach(() => {
    table.mockReset().mockResolvedValue(page([['a', 0.9], ['b', 0.5]], 2, 3));
    rawBlob.mockReset().mockRejectedValue(new Error('no'));
  });

  it('shows the rows and the matched count', async () => {
    renderViewer();
    expect(await screen.findByText('a')).toBeInTheDocument();
    expect(screen.getByText('2 of 3 rows')).toBeInTheDocument();
    expect(table).toHaveBeenCalledWith('r1', 'tables/t.json', expect.objectContaining({ offset: 0, limit: 25 }));
  });

  it('asks the server to sort when a header is clicked, then reverses', async () => {
    renderViewer();
    await userEvent.click(await screen.findByRole('button', { name: 'score' }));
    await waitFor(() => expect(table).toHaveBeenLastCalledWith('r1', 'tables/t.json', expect.objectContaining({ sort: 'score', desc: false })));
    await userEvent.click(screen.getByRole('button', { name: 'score' }));
    await waitFor(() => expect(table).toHaveBeenLastCalledWith('r1', 'tables/t.json', expect.objectContaining({ sort: 'score', desc: true })));
  });

  it('sends the search text and a column filter', async () => {
    renderViewer();
    await screen.findByText('a');
    await userEvent.type(screen.getByLabelText('Search'), 'zz');
    await waitFor(() => expect(table).toHaveBeenLastCalledWith('r1', 'tables/t.json', expect.objectContaining({ q: 'zz' })));
    await userEvent.selectOptions(screen.getByLabelText('Filter column'), 'score');
    await userEvent.selectOptions(screen.getByLabelText('Operator'), 'gt');
    await userEvent.type(screen.getByLabelText('Value'), '0.4');
    await waitFor(() => expect(table).toHaveBeenLastCalledWith('r1', 'tables/t.json', expect.objectContaining({ where: ['score:gt:0.4'] })));
  });

  it('pages with Next when more rows match than the page holds', async () => {
    table.mockResolvedValue(page([['a', 1]], 60, 60));
    renderViewer();
    await userEvent.click(await screen.findByRole('button', { name: 'Next' }));
    await waitFor(() => expect(table).toHaveBeenLastCalledWith('r1', 'tables/t.json', expect.objectContaining({ offset: 25 })));
  });

  it('draws a media cell as its path until the image loads', async () => {
    table.mockResolvedValue(page([['a', { type: 'image', filepath: 'images/a.png' }]]));
    renderViewer();
    expect(await screen.findByText('images/a.png')).toBeInTheDocument();
  });

  it('shows the error of a table that cannot be read', async () => {
    table.mockRejectedValue(new Error('boom'));
    renderViewer();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
