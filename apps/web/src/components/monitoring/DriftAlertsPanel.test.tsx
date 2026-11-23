import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { DriftAlert, DriftSettings } from '@/api/types';
import { DriftAlertList, DriftAlertsPanel } from './DriftAlertsPanel';

const settingsMock = vi.fn();
const saveMock = vi.fn();
const checkMock = vi.fn();
const listMock = vi.fn();
const listWsMock = vi.fn();
const ackMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  driftAlertsApi: {
    settings: (id: string) => settingsMock(id),
    saveSettings: (id: string, body: unknown) => saveMock(id, body),
    checkNow: (id: string) => checkMock(id),
    list: (id: string, params: unknown) => listMock(id, params),
    listForWorkspace: (id: string, params: unknown) => listWsMock(id, params),
    acknowledge: (id: string) => ackMock(id),
  },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

const SETTINGS: DriftSettings = {
  deployment_id: 'd-1',
  deployment_label: 'churn-prod',
  external: false,
  schedule_id: null,
  enabled: false,
  interval_seconds: null,
  cron: null,
  psi_threshold: 0.2,
  default_psi_threshold: 0.2,
  feature_thresholds: {},
  min_samples: 500,
  reference_rows: 500,
  window_rows: 500,
  resolve_ratio: 0.8,
  resolve_after: 2,
  live_since: '2026-11-01T00:00:00Z',
  min_rows: 1000,
  logs_since_live: 240,
  last_run_at: null,
  last_status: null,
  last_error: null,
  latest_report_at: null,
  features: [{ name: 'age', psi: 0.4, insufficient: false }],
};

const ALERT: DriftAlert = {
  id: 'a-1',
  workspace_id: 'w-1',
  deployment_id: 'd-1',
  deployment_label: 'prod-eu',
  drift_report_id: 'r-1',
  status: 'open',
  psi_threshold: 0.2,
  breached_features: [{ feature: 'age', psi: 0.41, threshold: 0.2 }],
  max_psi: 0.41,
  occurrences: 3,
  first_seen_at: '2026-11-10T00:00:00Z',
  last_seen_at: '2026-11-11T00:00:00Z',
  acknowledged_at: null,
  acknowledged_by: null,
  resolved_at: null,
  notifications: { webhook: 'queued', email: 'not_configured' },
  created_at: '2026-11-10T00:00:00Z',
};

beforeEach(() => {
  vi.clearAllMocks();
  settingsMock.mockResolvedValue(SETTINGS);
  listMock.mockResolvedValue({ items: [], total: 0 });
});

describe('<DriftAlertsPanel>', () => {
  it('explains the resolve hysteresis with the API ratio, defaulting to 80 %', async () => {
    settingsMock.mockResolvedValue({ ...SETTINGS, resolve_ratio: 0.6 });
    const first = render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    expect(await screen.findByText(/falls below 60 % of its threshold/)).toBeInTheDocument();
    first.unmount();
    const old: Partial<DriftSettings> = { ...SETTINGS };
    delete old.resolve_ratio;
    settingsMock.mockResolvedValue(old);
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    expect(await screen.findByText(/falls below 80 % of its threshold/)).toBeInTheDocument();
  });

  it('says which features PSI cannot monitor instead of showing them as stable', async () => {
    settingsMock.mockResolvedValue({
      ...SETTINGS,
      features: [
        { name: 'age', psi: 0.04, insufficient: false, not_monitored: false },
        { name: 'zip', psi: null, insufficient: false, not_monitored: true },
      ],
    });
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    expect(
      await screen.findByText(/1 feature is not monitored: no category holds 5%/),
    ).toBeInTheDocument();
  });

  it('shows a translated sentence for a check that stored nothing', async () => {
    checkMock.mockResolvedValue({
      report: null,
      alert: null,
      message: 'Not enough logged predictions since this model went live',
      message_code: 'drift_not_enough_logs',
      message_params: { total: 12, needed: 1000, min_samples: 500 },
    });
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    await user.click(await screen.findByRole('button', { name: /check now/i }));
    expect(
      await screen.findByText(/12 of 1000 needed with one-row requests/),
    ).toBeInTheDocument();
  });

  it('hides Check now, Save and Acknowledge for non-admin read-only roles', async () => {
    listMock.mockResolvedValue({ items: [ALERT], total: 1 });
    render(wrap(<DriftAlertsPanel deploymentId="d-1" canWrite={false} canAdmin={false} />));
    await screen.findByLabelText(/^PSI threshold/i);
    await screen.findByText(/Max PSI/);
    expect(screen.queryByRole('button', { name: /check now/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save thresholds/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /acknowledge/i })).not.toBeInTheDocument();
  });

  it('non-admin writers keep Acknowledge but lose Check now and Save', async () => {
    listMock.mockResolvedValue({ items: [ALERT], total: 1 });
    render(wrap(<DriftAlertsPanel deploymentId="d-1" canWrite canAdmin={false} />));
    await screen.findByLabelText(/^PSI threshold/i);
    expect(await screen.findByRole('button', { name: /acknowledge/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /check now/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save thresholds/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Only workspace admins can save thresholds/)).toBeInTheDocument();
  });

  it('saves the threshold, frequency and a per-feature override', async () => {
    saveMock.mockResolvedValue({ ...SETTINGS, schedule_id: 's-1', enabled: true });
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));

    const threshold = await screen.findByLabelText(/^PSI threshold/i);
    await user.clear(threshold);
    await user.type(threshold, '0.25');
    await user.selectOptions(screen.getByLabelText('Check frequency'), String(6 * 3600));
    await user.click(screen.getByRole('button', { name: /add override/i }));
    await user.type(screen.getByLabelText('Override 1 feature'), 'age');
    const ov = screen.getByLabelText('Override 1 threshold');
    await user.clear(ov);
    await user.type(ov, '0.5');
    await user.click(screen.getByRole('button', { name: /save thresholds/i }));

    await waitFor(() =>
      expect(saveMock).toHaveBeenCalledWith('d-1', {
        enabled: true,
        psi_threshold: 0.25,
        feature_thresholds: { age: 0.5 },
        min_samples: 500,
        reference_rows: 500,
        window_rows: 500,
        resolve_ratio: 0.8,
        resolve_after: 2,
        interval_seconds: 6 * 3600,
      }),
    );
  });

  it('rejects a non-positive threshold without calling the API', async () => {
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    const threshold = await screen.findByLabelText(/^PSI threshold/i);
    await user.clear(threshold);
    await user.type(threshold, '0');
    await user.click(screen.getByRole('button', { name: /save thresholds/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/greater than 0/i);
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('rejects the same feature twice in the overrides without calling the API', async () => {
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    await screen.findByLabelText(/^PSI threshold/i);
    for (let i = 1; i <= 2; i += 1) {
      await user.click(screen.getByRole('button', { name: /add override/i }));
      await user.type(screen.getByLabelText(`Override ${i} feature`), 'age');
    }
    await user.click(screen.getByRole('button', { name: /save thresholds/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/"age" appears twice/i);
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('reports a check that lacks data', async () => {
    checkMock.mockResolvedValue({
      report: null,
      alert: null,
      message: 'No feature has 500 values on both sides yet. Nothing was recorded.',
    });
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    await user.click(await screen.findByRole('button', { name: /check now/i }));
    expect(await screen.findByText(/nothing was recorded/i)).toBeInTheDocument();
  });

  it('states the real minimum from the settings and how many predictions are logged', async () => {
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    expect(
      await screen.findByText(/scoring starts after 1000 one-row predictions/i),
    ).toHaveTextContent(/240 logged so far/i);
  });

  it('rejects a minimum larger than the current window without calling the API', async () => {
    const user = userEvent.setup();
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    const win = await screen.findByLabelText(/^current window/i);
    await user.clear(win);
    await user.type(win, '300');
    await user.click(screen.getByRole('button', { name: /save thresholds/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot exceed/i);
    expect(saveMock).not.toHaveBeenCalled();
  });

  it('shows the empty state when there are no alerts', async () => {
    render(wrap(<DriftAlertsPanel deploymentId="d-1" />));
    expect(await screen.findByText('No drift alerts')).toBeInTheDocument();
  });
});

describe('<DriftAlertList>', () => {
  it('lists workspace alerts with breached features and acknowledges one', async () => {
    listWsMock.mockResolvedValue({ items: [ALERT], total: 1 });
    ackMock.mockResolvedValue({ ...ALERT, status: 'acknowledged' });
    const user = userEvent.setup();
    render(wrap(<DriftAlertList workspaceId="w-1" />));

    const row = (await screen.findByText('prod-eu')).closest('li')!;
    expect(within(row).getByText('Open')).toBeInTheDocument();
    expect(within(row).getByText(/age 0\.410 > 0\.2/)).toBeInTheDocument();
    expect(within(row).getByText(/Seen 3 times/)).toBeInTheDocument();
    expect(within(row).getByText(/Email not configured/)).toBeInTheDocument();

    await user.click(within(row).getByRole('button', { name: /acknowledge/i }));
    await waitFor(() => expect(ackMock).toHaveBeenCalledWith('a-1'));
    expect(listWsMock).toHaveBeenCalledWith('w-1', { status: undefined, limit: 20, offset: 0 });
  });

  it('steps back a page when acknowledging the last alert on the last page', async () => {
    const firstPage = Array.from({ length: 20 }, (_, i) => ({ ...ALERT, id: `a-${i + 10}` }));
    const last = { ...ALERT, id: 'a-last', deployment_label: 'last-one' };
    let acked = false;
    listWsMock.mockImplementation((_id: string, params: { offset: number }) => {
      if (acked) {
        // One fewer open alert: page 2 no longer exists.
        return Promise.resolve({ items: params.offset === 0 ? firstPage : [], total: 20 });
      }
      return Promise.resolve({ items: params.offset === 0 ? firstPage : [last], total: 21 });
    });
    ackMock.mockImplementation(() => {
      acked = true;
      return Promise.resolve({ ...last, status: 'acknowledged' });
    });
    const user = userEvent.setup();
    render(wrap(<DriftAlertList workspaceId="w-1" />));
    await screen.findAllByText('prod-eu');
    await user.click(screen.getByRole('button', { name: /next/i }));
    const row = (await screen.findByText('last-one')).closest('li')!;
    await user.click(within(row).getByRole('button', { name: /acknowledge/i }));

    await waitFor(() =>
      expect(listWsMock).toHaveBeenLastCalledWith('w-1', {
        status: undefined,
        limit: 20,
        offset: 0,
      }),
    );
    expect((await screen.findAllByText('prod-eu')).length).toBe(20);
    expect(screen.queryByText('No drift alerts')).not.toBeInTheDocument();
  });

  it('filters by status', async () => {
    listWsMock.mockResolvedValue({ items: [], total: 0 });
    const user = userEvent.setup();
    render(wrap(<DriftAlertList workspaceId="w-1" />));
    await screen.findByText('No drift alerts');
    await user.selectOptions(screen.getByLabelText(/filter alerts/i), 'resolved');
    await waitFor(() =>
      expect(listWsMock).toHaveBeenLastCalledWith('w-1', {
        status: 'resolved',
        limit: 20,
        offset: 0,
      }),
    );
    expect(await screen.findByText('No alerts with this status')).toBeInTheDocument();
  });
});
