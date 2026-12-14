import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { DatasetProfile } from '@/api/endpoints';
import { DataProfile } from './DataProfile';

const profileMock = vi.fn();

vi.mock('react-plotly.js', () => ({ default: () => null }));
vi.mock('@/api/endpoints', () => ({
  projectsApi: { list: () => Promise.resolve([]) },
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'WS' }) },
  membersApi: { list: () => Promise.resolve([]) },
  driversApi: {},
  dataSourcesApi: {
    get: () => Promise.resolve({ id: 'ds-1', name: 'churn.csv', description: null }),
    profile: (id: string, n: number) => profileMock(id, n),
  },
}));

function baseProfile(over: Partial<DatasetProfile> = {}): DatasetProfile {
  return {
    name: 'churn.csv',
    shape: { rows: 100, cols: 3 },
    memory_bytes: 2048,
    duplicates: 0,
    missing_total: 0,
    missing_pct: 0,
    type_counts: { numeric: 2, categorical: 1 },
    columns: [],
    correlations: null,
    warnings: [],
    sample: [],
    target: 'churn',
    duplicate_columns: [['a', 'a_copy']],
    leakage: {
      target: 'churn',
      scores: [{ column: 'refund_flag', strength: 0.93, measure: 'normalised mutual information' }],
      suspicious_threshold: 0.8,
      flagged: ['refund_flag'],
      sampling: {
        rows_total: 90000,
        rows_used: 50000,
        sampled: true,
        features_eligible: 250,
        features_scored: 200,
        feature_cap: 200,
        capped: true,
      },
    },
    class_balance: {
      target: 'churn',
      n_classes: 2,
      classes: [
        { value: 'no', count: 90, pct: 0.9 },
        { value: 'yes', count: 10, pct: 0.1 },
      ],
      majority_class: 'no',
      minority_class: 'yes',
      imbalance_ratio: 9,
    },
    quality: {
      score: 72.4,
      grade: 'C',
      applicable_weight: 100,
      explanation: 'score = 100 x ...',
      components: [
        { name: 'leakage', weight: 20, penalty: 1, detail: '1 column(s) associate strongly.' },
        { name: 'missing', weight: 20, penalty: 0, detail: '0.0% of cells are empty.' },
      ],
    },
    suggested_task: { task: 'classification', target: 'churn', reason: 'churn is a label with 2 values.' },
    ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/datasets/ds-1/profile']}>
        <Routes>
          <Route path="/workspaces/:wsId/datasets/:dataSourceId/profile" element={<DataProfile />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function openQuality() {
  await userEvent.click(await screen.findByRole('tab', { name: /^Quality/ }));
}

describe('DataProfile quality signals', () => {
  beforeEach(() => {
  profileMock.mockReset();
});

  it('shows score, breakdown, leakage statistic, duplicates, balance and sampling note', async () => {
    profileMock.mockResolvedValue(baseProfile({
      warnings: [
        { kind: 'possible_leakage', severity: 'error', column: 'refund_flag', message: 'refund_flag scores 0.93 against target churn' },
      ],
    }));
    renderPage();
    await openQuality();
    expect(await screen.findByTestId('quality-score')).toHaveTextContent('72');
    expect(screen.getByTestId('leakage-findings')).toHaveTextContent('normalised mutual information');
    expect(screen.getByTestId('duplicate-columns')).toHaveTextContent('a, a_copy');
    expect(screen.getByTestId('class-balance')).toHaveTextContent('90.0%');
    expect(screen.getByTestId('leakage-sampling')).toHaveTextContent('50,000 of 90,000 rows');
    expect(screen.getByTestId('leakage-sampling')).toHaveTextContent('200 of 250');
    expect(screen.getByTestId('suggested-task')).toHaveTextContent('Classification');
  });

  it('shows the reason without a task when none is suggested', async () => {
    profileMock.mockResolvedValue(baseProfile({
      suggested_task: { task: null, target: 'churn', reason: 'churn holds a single value.' },
      leakage: undefined,
      class_balance: null,
      duplicate_columns: [],
    }));
    renderPage();
    await openQuality();
    const box = await screen.findByTestId('suggested-task');
    expect(box).toHaveTextContent('No task suggested');
    expect(box).toHaveTextContent('single value');
    expect(screen.queryByTestId('leakage-sampling')).toBeNull();
  });

  it('explains that target-dependent checks are skipped without a target', async () => {
    profileMock.mockResolvedValue(baseProfile({ target: null, leakage: undefined, class_balance: null }));
    renderPage();
    await openQuality();
    expect(await screen.findByText(/No target column is recorded/)).toBeInTheDocument();
  });
});

describe('DataProfile columns table', () => {
  beforeEach(() => {
  profileMock.mockReset();
});

  const col = (name: string, missing_pct: number, unique: number) => ({
    name,
    dtype: 'float64',
    kind: 'numeric' as const,
    missing: 0,
    missing_pct,
    unique,
    cardinality_pct: 0.5,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: [],
  });

  it('lists columns in a sortable table with expandable details', async () => {
    profileMock.mockResolvedValue(
      baseProfile({ columns: [col('alpha', 0.1, 5), col('beta', 0.5, 9)] }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole('tab', { name: /^Columns/ }));
    const names = () =>
      screen.getAllByRole('row').slice(1).map((r) => r.textContent ?? '');
    expect(names()[0]).toContain('alpha');
    await userEvent.click(screen.getByRole('button', { name: 'Missing' }));
    await userEvent.click(screen.getByRole('button', { name: 'Missing' }));
    expect(names()[0]).toContain('beta');
    expect(screen.queryByText('Filled')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Expand beta' }));
    expect(screen.getByText('Filled')).toBeInTheDocument();
  });
});
