import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { PredRun, PredSchedule } from '@/api/types';
import { PredScheduleTab } from './PredScheduleTab';

const listMock = vi.fn();
const runsMock = vi.fn();
const linkMock = vi.fn();
const runNowMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  predSchedulesApi: {
    listForDeployment: (id: string) => listMock(id),
    runs: (id: string) => runsMock(id),
    createLink: (id: string) => linkMock(id),
    runNow: (id: string) => runNowMock(id),
    revokeLink: vi.fn(),
    patch: vi.fn(),
    remove: vi.fn(),
    recipients: vi.fn().mockResolvedValue({ items: [], max: 10 }),
    download: vi.fn(),
  },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
}));

function schedule(over: Partial<PredSchedule> = {}): PredSchedule {
  return {
    id: 's-1',
    workspace_id: 'w-1',
    deployment_id: 'd-1',
    deployment_slug: 'churn-v1',
    data_source_id: 'ds-1',
    data_source_name: 'customers',
    name: 'Customers at risk',
    enabled: true,
    timetable: { frequency: 'weekly', weekday: 0, hour: 8, minute: 0 },
    timezone: 'Europe/Madrid',
    output: {},
    delivery: {},
    link: { enabled: false, created_at: null, rotated_at: null },
    next_run_at: '2026-12-07T07:00:00Z',
    last_run_at: null,
    last_status: null,
    consecutive_failures: 0,
    last_run: null,
    created_at: '2026-11-29T00:00:00Z',
    created_by: 'u-1',
    ...over,
  };
}

function failedRun(): PredRun {
  return {
    id: 'r-1',
    schedule_id: 's-1',
    status: 'failed',
    trigger: 'schedule',
    created_at: '2026-11-30T07:00:00Z',
    started_at: null,
    finished_at: null,
    duration_ms: 1200,
    rows_in: null,
    rows_matched: null,
    rows_out: null,
    output_bytes: null,
    summary: null,
    delivery: null,
    warnings: [],
    error: 'x',
    error_code: 'pred_column_missing',
    error_params: { column: 'nope' },
    downloadable: false,
    download_url: null,
    expires_at: null,
  };
}

function renderTab(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PredScheduleTab deploymentId="d-1" workspaceId="w-1" active canWrite={canWrite} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue([]);
  runsMock.mockResolvedValue([]);
});

describe('PredScheduleTab', () => {
  it('invites editors to create the first schedule', async () => {
    renderTab();
    expect(await screen.findByText('No scheduled predictions yet.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /New schedule/ })).toBeInTheDocument();
  });

  it('lets viewers look but not change anything', async () => {
    listMock.mockResolvedValue([schedule()]);
    renderTab(false);
    expect(await screen.findByText('Customers at risk')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /New schedule/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run now' })).toBeNull();
    expect(screen.getByText('Only editors can manage the link.')).toBeInTheDocument();
  });

  it('describes the timetable and the data', async () => {
    listMock.mockResolvedValue([schedule()]);
    renderTab();
    expect(await screen.findByText(/Every .* at 08:00 \(Europe\/Madrid\)/)).toBeInTheDocument();
    expect(screen.getByText('Data: customers')).toBeInTheDocument();
  });

  it('shows the private link and the Google Sheets formula once, with copy buttons', async () => {
    listMock.mockResolvedValue([schedule()]);
    linkMock.mockResolvedValue({
      url: 'https://app.example.test/p/TOKEN.csv',
      importdata: '=IMPORTDATA("https://app.example.test/p/TOKEN.csv")',
      rotated: false,
    });
    renderTab();
    await userEvent.click(await screen.findByRole('button', { name: 'Create link' }));
    expect(
      await screen.findByDisplayValue('https://app.example.test/p/TOKEN.csv'),
    ).toBeInTheDocument();
    expect(screen.getByDisplayValue(/=IMPORTDATA\(/)).toBeInTheDocument();
    expect(screen.getByText(/shown only once/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /Copy/ }).length).toBeGreaterThanOrEqual(2);
  });

  it('starts a run and reports it', async () => {
    listMock.mockResolvedValue([schedule()]);
    runNowMock.mockResolvedValue({ id: 'r-1', status: 'queued' });
    renderTab();
    await userEvent.click(await screen.findByRole('button', { name: 'Run now' }));
    await waitFor(() => expect(runNowMock).toHaveBeenCalledWith('s-1'));
    expect(await screen.findByText(/Started\./)).toBeInTheDocument();
  });

  it('explains a failed run in plain words', async () => {
    listMock.mockResolvedValue([schedule({ consecutive_failures: 2, last_run: failedRun() })]);
    renderTab();
    expect(
      (await screen.findAllByText(/The column "nope" is not in the scored table/)).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText(/Failed 2 times in a row/)).toBeInTheDocument();
  });
});
