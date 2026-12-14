import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import axios from 'axios';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  predSinkApi: {
    get: vi.fn(),
    put: vi.fn(),
    disable: vi.fn(),
    sync: vi.fn(),
    health: vi.fn(),
    dashboard: vi.fn(),
    addDestination: vi.fn(),
    push: vi.fn(),
    removeDestination: vi.fn(),
    writeBack: vi.fn(),
    setWriteBack: vi.fn(),
  },
  connectionsApi: { list: vi.fn() },
}));

import { connectionsApi, predSinkApi } from '@/api/endpoints';
import type { PredSinkOn } from '@/api/predSinkTypes';
import { PredictionSinkCard, PredictionSinkHint } from '@/components/deploy/PredictionSinkCard';

const limits = {
  max_pred_sinks: 5,
  max_pred_sink_rows_per_day: 100000,
  max_pred_sink_retention_days: 90,
  max_pred_sink_destinations: 3,
};

const on: PredSinkOn = {
  configured: true,
  id: 's1',
  deployment_id: 'd1',
  enabled: true,
  sources: ['batch', 'schedule'],
  id_column: 'customer_id',
  extra_columns: ['region'],
  retention_days: 30,
  effective_retention_days: 30,
  table_name: 'predictions_churn_v1',
  data_source_id: 'ds1',
  health_data_source_id: 'ds2',
  rows_total: 1234,
  last_sync_at: '2026-12-13T10:00:00Z',
  last_materialized_at: null,
  last_error_code: null,
  rows_today: 10,
  rows_left_today: 99990,
  columns: [],
  destinations: [],
  limits,
};

function setup(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PredictionSinkCard deploymentId="d1" workspaceId="w1" canWrite={canWrite} isAdmin />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('PredictionSinkCard', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(predSinkApi.get).mockResolvedValue(on);
    vi.mocked(connectionsApi.list).mockResolvedValue([]);
  });

  it('shows the table, rows kept, the daily cap and links', async () => {
    setup();
    const status = await screen.findByTestId('sink-status');
    expect(within(status).getByText('predictions_churn_v1')).toBeInTheDocument();
    expect(within(status).getByText('1,234')).toBeInTheDocument();
    expect(within(status).getByText(/10 of 100,000 today/)).toBeInTheDocument();
    expect(within(status).getByRole('link', { name: 'Open the table as a dataset' })).toHaveAttribute(
      'href',
      '/workspaces/w1/datasets/ds1',
    );
    expect(within(status).getByRole('link', { name: 'Open in the SQL editor' })).toHaveAttribute(
      'href',
      '/workspaces/w1/queries',
    );
  });

  it('offers to publish when the deployment has no sink yet and sends the form', async () => {
    vi.mocked(predSinkApi.get).mockResolvedValue({ configured: false, table_name: 'predictions_churn_v1', limits, columns: [] });
    vi.mocked(predSinkApi.put).mockResolvedValue(on);
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Publish predictions' }));
    await waitFor(() => expect(predSinkApi.put).toHaveBeenCalled());
    expect(vi.mocked(predSinkApi.put).mock.calls[0]![1]).toMatchObject({
      enabled: true,
      sources: ['batch', 'schedule'],
      id_column: null,
      extra_columns: [],
    });
  });

  it('saves changed sources, id column and extra columns', async () => {
    vi.mocked(predSinkApi.put).mockResolvedValue(on);
    setup();
    const user = userEvent.setup();
    await screen.findByTestId('sink-status');
    await user.click(screen.getByRole('checkbox', { name: 'Online calls (sampled)' }));
    const idInput = screen.getByDisplayValue('customer_id');
    await user.clear(idInput);
    await user.type(idInput, 'order_id');
    await user.type(screen.getByPlaceholderText('region'), 'segment{Enter}');
    expect(screen.getByText('segment')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(predSinkApi.put).toHaveBeenCalled());
    expect(vi.mocked(predSinkApi.put).mock.calls[0]![1]).toMatchObject({
      sources: ['batch', 'schedule', 'online'],
      id_column: 'order_id',
      extra_columns: ['region', 'segment'],
      retention_days: 30,
    });
  });

  it('turns publishing off with the switch', async () => {
    vi.mocked(predSinkApi.put).mockResolvedValue({ ...on, enabled: false });
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('switch', { name: 'Publishing on' }));
    await waitFor(() => expect(predSinkApi.put).toHaveBeenCalled());
    expect(vi.mocked(predSinkApi.put).mock.calls[0]![1]).toMatchObject({ enabled: false });
  });

  it('refuses a retention above the cap before sending', async () => {
    setup();
    const user = userEvent.setup();
    await screen.findByTestId('sink-status');
    const days = screen.getByDisplayValue('30');
    await user.clear(days);
    await user.type(days, '120');
    expect(screen.getByRole('alert')).toHaveTextContent('at most 90 days');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('read-only roles see the status but no controls', async () => {
    setup(false);
    await screen.findByTestId('sink-status');
    expect(screen.getByText('Your role can see this but not change it.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sync now' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Model in production/ })).not.toBeInTheDocument();
  });

  it('shows a server error in the interface language', async () => {
    const err = Object.assign(new axios.AxiosError('x'), {
      response: { status: 402, data: { detail: 'x', code: 'pred_sink_limit_reached', params: { used: 5, cap: 5 } } },
    });
    vi.mocked(predSinkApi.get).mockResolvedValue({ configured: false, table_name: 't', limits, columns: [] });
    vi.mocked(predSinkApi.put).mockRejectedValue(err);
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Publish predictions' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already publishes predictions for 5 of the 5 deployments it may');
  });

  it('syncs now and reports it', async () => {
    vi.mocked(predSinkApi.sync).mockResolvedValue({ ...on, result: {} });
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Sync now' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Synced and republished.');
  });

  it('creates the dashboard and opens it', async () => {
    vi.mocked(predSinkApi.dashboard).mockResolvedValue({ dashboard_id: 'dash1', title: 'x' });
    setup();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /Model in production/ }));
    await waitFor(() => expect(predSinkApi.dashboard).toHaveBeenCalledWith('d1', 'en'));
  });
});

describe('PredictionSinkHint', () => {
  it('says whether the result is published as a table', async () => {
    vi.mocked(predSinkApi.get).mockResolvedValue(on);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <PredictionSinkHint deploymentId="d1" />
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId('sink-hint')).toHaveTextContent('published as the table predictions_churn_v1');
    expect(screen.getByRole('checkbox', { name: 'Publish the result as a table' })).toBeChecked();
  });
});
