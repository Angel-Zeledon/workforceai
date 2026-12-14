import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReportList, ReportSchedule } from '@/api/endpoints';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  recipients: vi.fn(),
  sendNow: vi.fn(),
  pause: vi.fn(),
  resume: vi.fn(),
  remove: vi.fn(),
  runs: vi.fn(),
  preview: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
}));

vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  reportsApi: m,
  dataSourcesApi: { list: vi.fn().mockResolvedValue([{ id: 'ds1', name: 'Sales' }]) },
  askDataApi: { history: vi.fn().mockResolvedValue([]) },
}));
vi.mock('@/api/metrics', () => ({ metricsApi: { list: vi.fn().mockResolvedValue([]) } }));

import { ScheduledReports } from './ScheduledReports';

const sched = (over: Partial<ReportSchedule> = {}): ReportSchedule => ({
  id: 'r1',
  workspace_id: 'ws1',
  name: 'Weekly revenue',
  language: 'en',
  enabled: true,
  mode: 'report',
  source: { kind: 'metric', data_source_id: 'ds1', metric: 'revenue' },
  source_info: { kind: 'metric', metric: 'revenue', data_source_id: 'ds1', data_source_name: 'Sales', grouped: false },
  timetable: { frequency: 'weekly', hour: 8, minute: 0, weekday: 0 },
  timezone: 'UTC',
  delivery: { email: { enabled: true, user_ids: ['u1'] }, webhook: { enabled: false } },
  alert: null,
  alert_state: { breached: false, last_fired_at: null, last_value: null },
  next_run_at: null,
  last_run_at: null,
  last_status: null,
  consecutive_failures: 0,
  last_run: null,
  created_at: null,
  created_by: null,
  ...over,
});

const list = (items: ReportSchedule[], can_write = true): ReportList => ({
  items,
  can_write,
  limits: { max_schedules: 5, max_recipients: 10, max_runs_per_day: 50, runs_today: 1, min_interval_minutes: 15, kinds: ['metric', 'query_plan'] },
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/w/ws1/x']}>
        <Routes>
          <Route path="/w/:wsId/x" element={<ScheduledReports />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  Object.values(m).forEach((f) => f.mockReset());
  m.recipients.mockResolvedValue({ items: [{ id: 'u1', name: 'Ana', email: 'a@x.io' }], max: 10 });
  m.runs.mockResolvedValue([]);
});

describe('ScheduledReports page', () => {
  it('shows the empty state and the new-report button to writers', async () => {
    m.list.mockResolvedValue(list([]));
    renderPage();
    expect(await screen.findByText('No scheduled reports yet')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'New report' }).length).toBeGreaterThan(0);
  });

  it('hides write actions from viewers', async () => {
    m.list.mockResolvedValue(list([sched()], false));
    renderPage();
    expect(await screen.findByText('Weekly revenue')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New report' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Send now' })).toBeNull();
  });

  it('lists a report with its caps and sends it now', async () => {
    m.list.mockResolvedValue(list([sched()]));
    m.sendNow.mockResolvedValue({ status: 'succeeded', error: null, error_code: null, error_params: {} });
    renderPage();
    expect(await screen.findByText('Weekly revenue')).toBeInTheDocument();
    expect(screen.getByText(/1 of 5 reports/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Send now' }));
    await waitFor(() => expect(m.sendNow).toHaveBeenCalledWith('r1'));
    expect(await screen.findByText('Sent.')).toBeInTheDocument();
  });

  it('pauses an active report and marks an alert whose condition holds', async () => {
    m.list.mockResolvedValue(
      list([sched({ mode: 'alert', alert: { op: 'gt', value: 5, cooldown_minutes: 60 }, alert_state: { breached: true, last_fired_at: null, last_value: 6 } })]),
    );
    m.pause.mockResolvedValue(sched());
    renderPage();
    expect(await screen.findByText('Condition holds')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(m.pause).toHaveBeenCalledWith('r1'));
  });

  it('asks before removing', async () => {
    m.list.mockResolvedValue(list([sched()]));
    m.remove.mockResolvedValue(undefined);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }));
    expect(screen.getByText(/Remove “Weekly revenue”/)).toBeInTheDocument();
    expect(m.remove).not.toHaveBeenCalled();
  });

  it('validates the form before saving', async () => {
    m.list.mockResolvedValue(list([]));
    renderPage();
    await userEvent.click((await screen.findAllByRole('button', { name: 'New report' }))[0]!);
    expect(await screen.findByText('Give the report a name.')).toBeInTheDocument();
    expect(m.create).not.toHaveBeenCalled();
  });
});
