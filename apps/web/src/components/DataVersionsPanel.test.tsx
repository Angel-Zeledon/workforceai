import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DataVersionsPanel } from './DataVersionsPanel';

const versions = vi.fn();
const diff = vi.fn();
vi.mock('@/api/dataval', () => ({
  datavalApi: {
    versions: (id: string) => versions(id),
    diff: (...a: unknown[]) => diff(...a),
  },
}));

function v(id: string, version: number, parent: string | null) {
  return {
    id,
    version,
    parent_id: parent,
    status: 'active',
    content_hash: `${id}abcdefghijkl`,
    row_count: 10 * version,
    column_count: 3,
    source_kind: 'postgres',
    trigger: 'manual',
    file_kept: true,
    created_at: null,
  };
}

describe('DataVersionsPanel', () => {
  it('lists versions with their parent and compares two by key', async () => {
    versions.mockResolvedValue({ versions: [v('b', 2, 'a'), v('a', 1, null)], active_id: 'b' });
    diff.mockResolvedValue({
      identical: false,
      rows: { from: 10, to: 20, delta: 10 },
      schema_changes: [{ kind: 'added', column: 'vip' }],
      breaking: false,
      stats: { available: false },
      row_diff: { available: true, added: 10, removed: 0, changed: 2 },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DataVersionsPanel dataSourceId="ds-1" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('v2')).toBeInTheDocument();
    // v1 is both a row and the parent shown on the v2 row.
    expect(screen.getAllByText('v1').length).toBeGreaterThan(0);
    await userEvent.type(screen.getByPlaceholderText(/id/), 'id');
    await userEvent.click(screen.getByRole('button', { name: /compare/i }));
    expect(await screen.findByText(/Rows added 10, removed 0, changed 2/)).toBeInTheDocument();
    expect(diff).toHaveBeenCalledWith('ds-1', 'a', 'b', 'id');
  });
});
