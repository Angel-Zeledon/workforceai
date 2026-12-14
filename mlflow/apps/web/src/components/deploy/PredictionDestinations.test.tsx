import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import axios from 'axios';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  predSinkApi: {
    addDestination: vi.fn(),
    push: vi.fn(),
    removeDestination: vi.fn(),
    writeBack: vi.fn(),
    setWriteBack: vi.fn(),
  },
  connectionsApi: { list: vi.fn() },
}));

import { connectionsApi, predSinkApi } from '@/api/endpoints';
import type { Connection } from '@/api/types';
import type { PredSinkDestination } from '@/api/predSinkTypes';
import { PredictionDestinations } from '@/components/deploy/PredictionDestinations';

const conn = (id: string, kind: string, name: string) => ({ id, kind, name, workspace_id: 'w1', config: {} }) as unknown as Connection;

const dest: PredSinkDestination = {
  id: 'x1',
  sink_id: 's1',
  connection_id: 'c1',
  target_table: 'analytics.ml_predictions',
  mode: 'merge',
  keys: ['prediction_id'],
  create_table: true,
  enabled: true,
  pushed_flush: 2,
  last_status: 'ok',
  last_error_code: null,
  last_error_params: null,
  last_rows: 42,
  last_at: '2026-12-13T10:00:00Z',
};

function setup(opts: { destinations?: PredSinkDestination[]; canWrite?: boolean; isAdmin?: boolean } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PredictionDestinations
        deploymentId="d1"
        workspaceId="w1"
        destinations={opts.destinations ?? []}
        canWrite={opts.canWrite ?? true}
        isAdmin={opts.isAdmin ?? true}
      />
    </QueryClientProvider>,
  );
}

describe('PredictionDestinations', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(connectionsApi.list).mockResolvedValue([conn('c1', 'postgres', 'Warehouse'), conn('c2', 'oracle', 'Legacy'), conn('c3', 'bigquery', 'BQ')]);
    vi.mocked(predSinkApi.writeBack).mockResolvedValue({ connection_id: 'c1', kind: 'postgres', supported: true, enabled: true, allowed_schema: null });
  });

  it('lists only connections the server can write to', async () => {
    setup();
    const select = await screen.findByRole('combobox', { name: /Connection/ });
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3));
    expect(within(select).queryByText(/Legacy/)).not.toBeInTheDocument();
  });

  it('says so when there is no writable connection', async () => {
    vi.mocked(connectionsApi.list).mockResolvedValue([conn('c2', 'oracle', 'Legacy')]);
    setup();
    expect(await screen.findByText(/no Postgres, Redshift, MySQL/)).toBeInTheDocument();
  });

  it('adds a merge destination with the default key', async () => {
    vi.mocked(predSinkApi.addDestination).mockResolvedValue(dest);
    setup();
    const user = userEvent.setup();
    const select = await screen.findByRole('combobox', { name: /Connection/ });
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3));
    await user.selectOptions(select, 'c1');
    await user.type(screen.getByPlaceholderText('analytics.ml_predictions'), 'analytics.ml_predictions');
    await user.click(screen.getByRole('button', { name: 'Add destination' }));
    await waitFor(() => expect(predSinkApi.addDestination).toHaveBeenCalled());
    expect(predSinkApi.addDestination).toHaveBeenCalledWith('d1', {
      connection_id: 'c1',
      target_table: 'analytics.ml_predictions',
      mode: 'merge',
      keys: ['prediction_id'],
      create_table: true,
    });
  });

  it('shows the server refusal when writing is not enabled on the connection', async () => {
    const err = Object.assign(new axios.AxiosError('x'), {
      response: { status: 403, data: { detail: 'x', code: 'pred_sink_write_not_enabled', params: {} } },
    });
    vi.mocked(predSinkApi.addDestination).mockRejectedValue(err);
    setup();
    const user = userEvent.setup();
    const select = await screen.findByRole('combobox', { name: /Connection/ });
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3));
    await user.selectOptions(select, 'c1');
    await user.type(screen.getByPlaceholderText('analytics.ml_predictions'), 'public.preds');
    await user.click(screen.getByRole('button', { name: 'Add destination' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Writing through this connection is not allowed yet');
  });

  it('an administrator can allow writing; others only see the state', async () => {
    vi.mocked(predSinkApi.writeBack).mockResolvedValue({ connection_id: 'c1', kind: 'postgres', supported: true, enabled: false, allowed_schema: null });
    vi.mocked(predSinkApi.setWriteBack).mockResolvedValue({ connection_id: 'c1', kind: 'postgres', supported: true, enabled: true, allowed_schema: null });
    setup();
    const user = userEvent.setup();
    const select = await screen.findByRole('combobox', { name: /Connection/ });
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3));
    await user.selectOptions(select, 'c1');
    await user.click(await screen.findByRole('switch', { name: 'Writing allowed on this connection' }));
    await waitFor(() => expect(predSinkApi.setWriteBack).toHaveBeenCalledWith('w1', 'c1', { enabled: true, allowed_schema: null }));
  });

  it('non-admins cannot flip the switch', async () => {
    setup({ isAdmin: false });
    const user = userEvent.setup();
    const select = await screen.findByRole('combobox', { name: /Connection/ });
    await waitFor(() => expect(within(select).getAllByRole('option')).toHaveLength(3));
    await user.selectOptions(select, 'c1');
    expect(await screen.findByRole('switch', { name: 'Writing allowed on this connection' })).toBeDisabled();
    expect(screen.getByText('Only a workspace administrator can change this.')).toBeInTheDocument();
  });

  it('lists a destination with its last result and can write now or remove it', async () => {
    vi.mocked(predSinkApi.push).mockResolvedValue({ result: {}, destination: dest });
    vi.mocked(predSinkApi.removeDestination).mockResolvedValue(undefined);
    setup({ destinations: [dest] });
    const user = userEvent.setup();
    expect(await screen.findByText('analytics.ml_predictions')).toBeInTheDocument();
    expect(screen.getByText(/Wrote 42 rows/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Write now' }));
    await waitFor(() => expect(predSinkApi.push).toHaveBeenCalledWith('x1'));
    await user.click(screen.getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(predSinkApi.removeDestination).toHaveBeenCalledWith('x1'));
  });

  it('read-only roles get no add form or buttons', async () => {
    setup({ destinations: [dest], canWrite: false });
    expect(await screen.findByText('analytics.ml_predictions')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add destination' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Write now' })).not.toBeInTheDocument();
  });
});
