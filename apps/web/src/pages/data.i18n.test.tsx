/**
 * No-raw-literal coverage for the `data` namespace: datasets, data sources,
 * the Add data dialog, the EDA modal and page, data quality, the column
 * picker, the sample browser and the AI dataset consultant.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { DatasetColumn, DatasetProfile } from '@/api/endpoints';
import { AllDatasets } from '@/pages/AllDatasets';
import { Datasets } from '@/pages/Datasets';
import { DataProfile } from '@/pages/DataProfile';
import { AddDataDialog } from '@/components/AddDataDialog';
import { AnalyzeDatasetModal } from '@/components/AnalyzeDatasetModal';
import { ColumnPickerModal } from '@/components/ColumnPickerModal';
import { DatasetExploreModal } from '@/components/DatasetExploreModal';
import { DataSourcesSection } from '@/components/DataSourcesSection';
import { SampleDatasetsBrowserModal } from '@/components/SampleDatasetsBrowserModal';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  dsList: vi.fn(),
  dsGet: vi.fn(),
  profile: vi.fn(),
  versions: vi.fn(),
  kinds: vi.fn(),
  connList: vi.fn(),
  connTest: vi.fn(),
  tables: vi.fn(),
  preview: vi.fn(),
  analyze: vi.fn(),
  samples: vi.fn(),
  autoGet: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'Acme' }) },
  dataSourcesApi: {
    list: m.dsList,
    get: m.dsGet,
    profile: m.profile,
    remove: vi.fn(),
    uploadCsv: vi.fn(),
    uploadExcel: vi.fn(),
    uploadParquet: vi.fn(),
  },
  datasetsApi: { list: m.versions, refresh: vi.fn() },
  autoRefreshApi: { get: m.autoGet, put: vi.fn(), accept: vi.fn() },
  connectionsApi: {
    kinds: m.kinds,
    list: m.connList,
    create: vi.fn(),
    test: m.connTest,
    tables: m.tables,
    preview: m.preview,
    registerAsDataSource: vi.fn(),
    delete: vi.fn(),
  },
  secretsApi: { list: vi.fn().mockResolvedValue([]), create: vi.fn(), delete: vi.fn() },
  llmApi: { analyzeDataset: m.analyze },
  sampleDatasetsApi: { list: m.samples, register: vi.fn() },
}));
// Owned by other groups (connection fields) or third-party (Plotly).
vi.mock('@/components/ConnectionForm', () => ({
  ConnectionFields: () => null,
  MaturityBadge: () => null,
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));

function column(over: Partial<DatasetColumn>): DatasetColumn {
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

const COLUMNS: DatasetColumn[] = [
  column({
    name: 'age',
    missing: 60,
    missing_pct: 0.6,
    unique: 8,
    stats: { min: 1, max: 90, mean: 40.5, median: 39, std: 12.25, q1: 30, q3: 50, skew: 0.1, kurtosis: 2, zeros_pct: 0, outliers_iqr: 3 },
    histogram: [
      { bin_start: 0, bin_end: 10, count: 4 },
      { bin_start: 10, bin_end: 20, count: 9 },
    ],
    sample_values: [21, 34],
  }),
  column({
    name: 'plan',
    dtype: 'object',
    kind: 'categorical',
    unique: 60,
    cardinality_pct: 0.9,
    is_id_like: true,
    is_constant: true,
    top_values: [
      { value: 'gold', count: 40, pct: 40 },
      { value: '', count: 10, pct: 10 },
    ],
    sample_values: ['gold'],
  }),
  column({ name: 'income', missing: 5, missing_pct: 0.05 }),
];

function profile(over: Partial<DatasetProfile> = {}): DatasetProfile {
  return {
    name: 'churn.csv',
    shape: { rows: 100, cols: 3 },
    memory_bytes: 204800,
    duplicates: 2,
    missing_total: 65,
    missing_pct: 0.2,
    type_counts: { numeric: 2, categorical: 1 },
    columns: COLUMNS,
    correlations: { columns: ['age', 'income'], matrix: [[1, -0.5], [-0.5, 1]] },
    warnings: [
      { kind: 'missing', severity: 'warn', column: 'age', message: 'age is 60% empty', params: { pct: 60 } },
      { kind: 'possible_leakage', severity: 'error', column: 'income', message: 'income scores 0.93', params: { strength: 0.93, measure_code: 'nmi', target: 'churn', rows: 200, verdict: 'certain' } },
      { kind: 'class_imbalance', severity: 'info', column: null, message: 'imbalanced 9:1', params: { target: 'churn', ratio: 9, majority: 'no', majority_count: 90, majority_pct: 90, minority: 'yes', minority_count: 10, minority_pct: 10 } },
    ],
    sample: [{ age: 21, plan: 'gold', income: null }],
    target: 'churn',
    duplicate_columns: [['a', 'a_copy']],
    leakage: {
      target: 'churn',
      scores: [{ column: 'income', strength: 0.93, measure: 'normalised mutual information', measure_code: 'nmi' }],
      suspicious_threshold: 0.8,
      flagged: ['income'],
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
      n_classes: 9,
      classes: Array.from({ length: 9 }, (_, i) => ({ value: `k${i}`, count: 10, pct: 0.1 })),
      majority_class: 'k0',
      minority_class: 'k8',
      imbalance_ratio: 9,
    },
    quality: {
      score: 72.4,
      grade: 'C',
      applicable_weight: 100,
      explanation: 'score = 100 x ...',
      components: [
        { name: 'leakage', weight: 20, penalty: 1, detail: '1 column(s) associate strongly.', params: { count: 1 } },
        { name: 'missing', weight: 20, penalty: 0, detail: '0.0% of cells are empty.', params: { pct: 0, floor: 20 } },
      ],
    },
    suggested_task: { task: 'classification', target: 'churn', reason: 'churn is a label with 2 values.', reason_code: 'label_binary', params: { target: 'churn', dtype: 'object', unique: 2, rows: 200 } },
    ...over,
  };
}

const SOURCE = {
  id: 'ds-1',
  workspace_id: 'ws-1',
  name: 'sales.parquet',
  kind: 'parquet_upload',
  description: null,
  config: { rows: 1200, size_bytes: 2048, columns: ['a', 'b'] },
  created_at: '',
  created_by: 'u',
};

// Data shown verbatim: names, ids, column names, server messages, dtypes.
const DATA = [
  'Acme',
  'churn-api',
  'sales.parquet',
  'churn.csv',
  'parquet_upload',
  'age',
  'plan',
  'income',
  'gold',
  'churn',
  'float64',
  'object',
  /k\d/,
  /ds-1/,
  // Formatter output: byte sizes (with neighbouring separators) and dates.
  /[·\s]*[\d.,]+ [KMGT]?B[·\s]*/,
  /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M/,
  /[·\s]*csv_upload/,
];

function wrap(path = '/', route?: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          {route ? (
            <Routes>
              <Route path={route} element={children} />
            </Routes>
          ) : (
            children
          )}
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  m.dsList.mockResolvedValue([SOURCE]);
  m.dsGet.mockResolvedValue({ ...SOURCE, name: 'churn.csv', kind: 'csv_upload' });
  m.profile.mockResolvedValue(profile());
  m.versions.mockResolvedValue([
    {
      id: 'v-2',
      version: 2,
      row_count: 1,
      byte_count: 4096,
      created_at: '2026-11-01T10:00:00Z',
      schema_json: {
        columns: [{ name: 'age', dtype: 'float64', nullable: true, sample: 21 }],
        sample_rows: [{ age: 21 }],
      },
    },
    { id: 'v-1', version: 1, row_count: null, byte_count: null, created_at: null, schema_json: null },
  ]);
  m.autoGet.mockResolvedValue({
    data_source_id: 'ds-1',
    refreshable: true,
    reason: null,
    last_refreshed_at: '2026-11-28T10:00:00Z',
    last_checked_at: '2026-11-29T03:00:00Z',
    last_status: 'error',
    last_error_code: 'auth_failed',
    failures_in_a_row: 2,
    schedule: {
      id: 's-1',
      enabled: true,
      frequency: 'daily',
      hour: 3,
      weekday: 0,
      schedule: { cron: '5 3 * * *' },
      next_run_at: '2026-11-30T03:05:00Z',
      last_run_at: '2026-11-29T03:05:00Z',
      last_status: 'ok',
    },
    settings: {
      keep: 5,
      schema_policy: 'pause',
      notify: true,
      on_change: { retrain_deployment_ids: [], rerun_pipeline_ids: [], drift_check: false },
    },
    held: {
      id: 'v-3',
      version: 3,
      created_at: '2026-11-29T03:05:00Z',
      row_count: 10,
      byte_count: 100,
      columns: 2,
      status: 'held',
      trigger: 'schedule',
      schema_changes: [{ kind: 'removed', column: 'plan' }],
      has_file: true,
    },
    history: [
      {
        id: 'v-3',
        version: 3,
        created_at: '2026-11-29T03:05:00Z',
        row_count: 10,
        byte_count: 100,
        columns: 2,
        status: 'held',
        trigger: 'schedule',
        schema_changes: [{ kind: 'removed', column: 'plan' }],
        has_file: true,
      },
    ],
    linked: {
      pipelines: [{ id: 'p-1', name: 'churn', version: 1, project_id: 'pr-1' }],
      deployments: [{ id: 'd-1', slug: 'churn-api', status: 'active', has_retrain_schedule: false }],
    },
  });
  m.kinds.mockResolvedValue({
    kinds: ['postgres'],
    catalogue: [{ kind: 'postgres', maturity: 'stable' }],
  });
  m.connList.mockResolvedValue([{ id: 'c-1', name: 'warehouse', kind: 'postgres' }]);
  m.connTest.mockResolvedValue({ ok: true, error: null });
  m.tables.mockResolvedValue({ tables: ['orders'] });
  m.preview.mockResolvedValue({ columns: [{ name: 'id' }], sample_rows: [{ id: 1 }], row_count: 5000 });
  m.analyze.mockResolvedValue({
    provider: 'anthropic',
    model_name: 'claude-sonnet-4-5',
    latency_ms: 123.4,
    response_json: {
      suggested_config_json: { task_type: 'classification' },
      suggested_action: 'Run a classification compare.',
      reasoning_summary: 'Target has two classes.',
      risk_flags: ['small_sample'],
    },
  });
  m.samples.mockResolvedValue([
    {
      name: 'iris',
      default_task: 'Classification (Multiclass)',
      instances: 150,
      attributes: 5,
      size_bytes: 4500,
      target_1: 'species',
      has_missing: true,
      available: false,
    },
    {
      name: 'boston',
      default_task: 'Regression',
      instances: 506,
      attributes: 14,
      size_bytes: 2_000_000,
      target_1: null,
      has_missing: false,
      available: true,
    },
  ]);
});

describe('no raw literals', () => {
  it('all datasets page with a loaded source list and the delete dialog', async () => {
    renderPseudo(<AllDatasets />, { wrapper: wrap('/workspaces/ws-1/datasets', '/workspaces/:wsId/datasets') });
    await screen.findByText('sales.parquet');
    await screen.findByText('Acme');
    await userEvent.click(screen.getByRole('button', { name: pseudo('Delete sales.parquet') }));
    await screen.findByText(pseudo('Delete data source'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('data sources empty state', async () => {
    m.dsList.mockResolvedValue([]);
    renderPseudo(<DataSourcesSection workspaceId="ws-1" />, { wrapper: wrap() });
    await screen.findByText(pseudo('No data sources yet'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('dataset versions with schema and sample rows', async () => {
    renderPseudo(<Datasets />, {
      wrapper: wrap('/workspaces/ws-1/datasets/ds-1', '/workspaces/:wsId/datasets/:dataSourceId'),
    });
    await screen.findByText(pseudo('Sample rows (1)'));
    expect(screen.getAllByText('churn.csv')[0]).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('dataset versions empty', async () => {
    m.versions.mockResolvedValue([]);
    renderPseudo(<Datasets />, {
      wrapper: wrap('/workspaces/ws-1/datasets/ds-1', '/workspaces/:wsId/datasets/:dataSourceId'),
    });
    await screen.findByText(pseudo('No snapshots yet'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('add data dialog: upload tab', async () => {
    renderPseudo(<AddDataDialog workspaceId="ws-1" open onClose={() => {}} />, { wrapper: wrap() });
    await screen.findByText(pseudo('Drag a file here, or choose one from disk.'));
    expectNoRawLiterals();
  });

  it('add data dialog: database tab through a tested connection and a preview', async () => {
    const user = userEvent.setup();
    renderPseudo(<AddDataDialog workspaceId="ws-1" open onClose={() => {}} initialTab="database" />, {
      wrapper: wrap(),
    });
    await user.click(await screen.findByRole('button', { name: /PostgreSQL/ }));
    await screen.findByRole('option', { name: 'warehouse' });
    await user.selectOptions(screen.getByRole('combobox', { name: pseudo('Connection') }), 'c-1');
    await user.click(screen.getByRole('button', { name: pseudo('Test connection') }));
    await screen.findByText(pseudo('Connection works'));
    await screen.findByRole('option', { name: 'orders' });
    await user.selectOptions(screen.getByRole('combobox', { name: pseudo('Table') }), 'orders');
    await user.click(screen.getByRole('button', { name: pseudo('Preview rows') }));
    await screen.findByText(pseudo('5,000 rows total · showing the first 1'));
    expectNoRawLiterals(document.body, { allow: ['PostgreSQL', 'warehouse', 'orders', 'warehouse:orders'] });
  });

  it('AI dataset consultant with advice', async () => {
    renderPseudo(
      <AnalyzeDatasetModal workspaceId="ws-1" dataSourceId="ds-1" dataSourceName="churn.csv" open onClose={() => {}} />,
      { wrapper: wrap() },
    );
    await userEvent.click(await screen.findByRole('button', { name: pseudo('Analyze') }));
    await screen.findByText(pseudo('Suggested action'));
    expect(screen.getByText('Run a classification compare.')).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('column picker with a picked numeric column', async () => {
    renderPseudo(
      <ColumnPickerModal open onClose={() => {}} dataSourceId="ds-1" dataSourceName="churn.csv" selected="age" onSelect={() => {}} />,
      { wrapper: wrap() },
    );
    await screen.findByText(pseudo('min 1 · median 39 · max 90'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('sample datasets browser', async () => {
    renderPseudo(<SampleDatasetsBrowserModal workspaceId="ws-1" open onClose={() => {}} />, { wrapper: wrap() });
    await screen.findByText('iris');
    expect(screen.getByText(pseudo('not on disk'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...DATA, 'iris', 'boston', 'species'] });
  });

  it('explore modal: columns, overview and correlations tabs', async () => {
    const user = userEvent.setup();
    renderPseudo(<DatasetExploreModal dataSourceId="ds-1" dataSourceName="churn.csv" open onClose={() => {}} />, {
      wrapper: wrap(),
    });
    await screen.findByText(pseudo('Distribution'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: /plan/ }));
    await screen.findByText(pseudo('Top 2 values'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: /Overview/ }));
    await screen.findByText(pseudo('Type distribution'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Correlations') }));
    await screen.findByText(pseudo('Top 1 strongest correlations'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('explore modal: a clean dataset with no warnings', async () => {
    m.profile.mockResolvedValue(
      profile({ warnings: [], correlations: null, columns: [column({ name: 'age' })] }),
    );
    const user = userEvent.setup();
    renderPseudo(<DatasetExploreModal dataSourceId="ds-1" dataSourceName="churn.csv" open onClose={() => {}} />, {
      wrapper: wrap(),
    });
    await user.click(await screen.findByRole('button', { name: pseudo('Overview') }));
    await screen.findByText(pseudo('Nothing flagged.'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('data profile: every tab, an expanded column and the quality panel', async () => {
    const user = userEvent.setup();
    renderPseudo(<DataProfile />, {
      wrapper: wrap('/workspaces/ws-1/datasets/ds-1/profile', '/workspaces/:wsId/datasets/:dataSourceId/profile'),
    });
    await screen.findByText(pseudo('Column types'));
    await screen.findByText('Acme');
    expectNoRawLiterals(document.body, { allow: DATA });

    await user.click(screen.getByRole('tab', { name: /Columns/ }));
    await user.click(screen.getByRole('button', { name: pseudo('Expand age') }));
    await screen.findByText(pseudo('Statistics'));
    expectNoRawLiterals(document.body, { allow: DATA });
    await user.click(screen.getByRole('button', { name: pseudo('Expand plan') }));
    await screen.findByText(pseudo('Top values'));
    expectNoRawLiterals(document.body, { allow: DATA });

    await user.click(screen.getByRole('tab', { name: /Correlations/ }));
    await screen.findByText(pseudo('Pearson correlation'));
    expectNoRawLiterals(document.body, { allow: DATA });

    await user.click(screen.getByRole('tab', { name: /Missing/ }));
    await screen.findByText(pseudo('Missing rate by column'));
    expectNoRawLiterals(document.body, { allow: DATA });

    await user.click(screen.getByRole('tab', { name: /Quality/ }));
    await screen.findByTestId('quality-score');
    await screen.findByText(pseudo('Strongest associations with the target'));
    expectNoRawLiterals(document.body, { allow: [...DATA, 'C', 'a, a_copy'] });

    await user.click(screen.getByRole('tab', { name: /Sample/ }));
    await waitFor(() => expect(screen.getByRole('table')).toBeInTheDocument());
    expectNoRawLiterals(document.body, { allow: DATA });
  });

  it('data profile: empty quality signals, no target and no sample', async () => {
    m.profile.mockResolvedValue(
      profile({
        target: null,
        leakage: undefined,
        class_balance: null,
        duplicate_columns: [],
        warnings: [],
        sample: [],
        correlations: null,
        suggested_task: { task: null, target: null, reason: 'No label found.', reason_code: 'constant_target', params: { target: 'churn', rows: 200 } },
        columns: [column({ name: 'age' })],
        missing_total: 0,
        missing_pct: 0,
      }),
    );
    const user = userEvent.setup();
    renderPseudo(<DataProfile />, {
      wrapper: wrap('/workspaces/ws-1/datasets/ds-1/profile', '/workspaces/:wsId/datasets/:dataSourceId/profile'),
    });
    await screen.findByText(pseudo('No quality issues detected. Dataset looks clean.'));
    await user.click(screen.getByRole('tab', { name: /Quality/ }));
    await screen.findByText(pseudo('No task suggested'));
    expectNoRawLiterals(document.body, { allow: [...DATA, 'C', 'No label found.'] });
    await user.click(screen.getByRole('tab', { name: /Missing/ }));
    await screen.findByText(pseudo('No missing values across any column. Clean dataset.'));
    await user.click(screen.getByRole('tab', { name: /Sample/ }));
    await screen.findByText(pseudo('No sample rows available.'));
    expectNoRawLiterals(document.body, { allow: DATA });
  });
});

describe('Spanish', () => {
  it('the data sources section and the profile page switch language', async () => {
    await act(() => setLanguage('es'));
    const { unmount } = render(<DataSourcesSection workspaceId="ws-1" />, { wrapper: wrap() });
    expect(await screen.findByRole('heading', { name: 'Fuentes de datos' })).toBeInTheDocument();
    expect(await screen.findByText(/filas/)).toBeInTheDocument();
    unmount();
    render(<DataProfile />, {
      wrapper: wrap('/workspaces/ws-1/datasets/ds-1/profile', '/workspaces/:wsId/datasets/:dataSourceId/profile'),
    });
    expect(await screen.findByText('Tipos de columna')).toBeInTheDocument();
    await act(() => i18n.changeLanguage('en'));
    expect(await screen.findByText('Column types')).toBeInTheDocument();
  });
});
