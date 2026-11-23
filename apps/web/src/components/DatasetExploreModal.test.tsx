import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError, type AxiosResponse } from 'axios';
import { DatasetExploreModal } from './DatasetExploreModal';

const profileMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  projectsApi: { list: () => Promise.resolve([]) },
  dataSourcesApi: {
    profile: (id: string, rows: number) => profileMock(id, rows),
  },
}));

function column(over: Record<string, unknown>) {
  return {
    name: 'c',
    dtype: 'float64',
    kind: 'numeric',
    missing: 0,
    missing_pct: 0,
    unique: 100,
    cardinality_pct: 1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [],
    ...over,
  };
}

// The API reports missing_pct / cardinality_pct as 0-1 fractions.
function profile() {
  return {
    name: 'demo',
    shape: { rows: 100, cols: 2 },
    memory_bytes: 1024,
    duplicates: 0,
    missing_total: 60,
    missing_pct: 0.6,
    type_counts: { numeric: 2 },
    columns: [
      column({ name: 'sparse_col', missing: 60, missing_pct: 0.6 }),
      column({ name: 'dense_col', missing: 5, missing_pct: 0.05 }),
    ],
    correlations: null,
    warnings: [],
    sample: [],
  };
}

function renderModal() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DatasetExploreModal
        dataSourceId="ds-1"
        dataSourceName="demo"
        open
        onClose={() => {}}
      />
    </QueryClientProvider>,
  );
}

describe('<DatasetExploreModal> fraction units', () => {
  it('shows the overall missing share as a percentage, not a fraction', async () => {
    profileMock.mockResolvedValue(profile());
    renderModal();
    await waitFor(() => expect(screen.getByText('60.0%')).toBeTruthy());
  });

  it('flags a column that is 60% missing as sparse (fraction compared to 0.5)', async () => {
    profileMock.mockResolvedValue(profile());
    renderModal();
    await waitFor(() => expect(screen.getAllByText('sparse').length).toBeGreaterThan(0));
    expect(screen.getAllByTitle('60% missing.').length).toBeGreaterThan(0);
  });

  it('does not flag a 5% missing column as sparse', async () => {
    const p = profile();
    p.columns = [column({ name: 'dense_col', missing: 5, missing_pct: 0.05 })];
    profileMock.mockResolvedValue(p);
    renderModal();
    await waitFor(() => expect(screen.getAllByText('dense_col').length).toBeGreaterThan(0));
    expect(screen.queryAllByText('sparse')).toHaveLength(0);
  });
});

describe('<DatasetExploreModal> accessibility', () => {
  it('labels the column filter and makes column warnings keyboard buttons', async () => {
    const p = profile();
    p.warnings = [
      { kind: 'high_missing', severity: 'warn', column: 'sparse_col', message: 'Mostly empty column.' },
    ] as never;
    profileMock.mockResolvedValue(p);
    renderModal();
    expect(await screen.findByRole('textbox', { name: /Filter columns/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Overview/ }));
    const warning = await screen.findByRole('button', { name: /Mostly empty column\./ });
    warning.focus();
    await userEvent.keyboard('{Enter}');
    expect(screen.getByRole('button', { name: /^Columns/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('gives the correlation heatmap a text alternative', async () => {
    const p = profile();
    p.correlations = { columns: ['sparse_col', 'dense_col'], matrix: [[1, 0.5], [0.5, 1]] } as never;
    profileMock.mockResolvedValue(p);
    renderModal();
    await userEvent.click(await screen.findByRole('button', { name: /^Correlations/ }));
    expect(await screen.findByRole('img', { name: /Correlation heatmap of 2 columns/ })).toBeInTheDocument();
  });
});

describe('<DatasetExploreModal> errors', () => {
  it("shows the server's error text, not the raw axios status message", async () => {
    const detail = 'Profiling a database source needs the role that can run its SQL.';
    const response = { status: 403, data: { detail } } as unknown as AxiosResponse;
    profileMock.mockRejectedValue(
      new AxiosError('Request failed with status code 403', 'ERR_BAD_REQUEST', undefined, undefined, response),
    );
    renderModal();
    await waitFor(() => expect(screen.getByText(/Profile failed: .*Profiling a database source needs the role/)).toBeTruthy());
    expect(screen.queryByText(/status code 403/)).toBeNull();
  });
});
