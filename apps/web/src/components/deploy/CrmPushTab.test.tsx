import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { i18n } from '@/i18n';
import type { CrmPushPreview, CrmPushRun } from '@/api/crmPush';
import { CrmPushTab } from './CrmPushTab';

const sendMock = vi.fn();
const listMock = vi.fn();
const cancelMock = vi.fn();

vi.mock('@/api/crmPush', async (orig) => ({
  ...(await orig<typeof import('@/api/crmPush')>()),
  crmPushApi: {
    cancel: (...a: unknown[]) => cancelMock(...a),
    send: (...a: unknown[]) => sendMock(...a),
    list: (id: string) => listMock(id),
  },
}));
vi.mock('@/api/endpoints', () => ({
  connectionsApi: {
    list: vi.fn().mockResolvedValue([
      { id: 'c-hs', name: 'My HubSpot', kind: 'hubspot' },
      { id: 'c-pg', name: 'Warehouse', kind: 'postgres' },
    ]),
  },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([{ id: 'ds-1', name: 'customers' }]) },
}));

function preview(over: Partial<CrmPushPreview> = {}): CrmPushPreview {
  return {
    dry_run: true,
    run_id: null,
    counts: { rows_read: 100, opted_out: 4, control: 9, skipped: 2, to_write: 94 },
    sample: [{ id: '1001', score: '0.8123', decision: 'yes' }],
    warnings: [],
    fields: { score: 'mymlflow_score', decision: 'mymlflow_decision' },
    control_pct: 10,
    suggested_control_pct: 10,
    has_rule: true,
    max_people: 50000,
    ...over,
  };
}

function run(over: Partial<CrmPushRun> = {}): CrmPushRun {
  return {
    id: 'r-1',
    kind: 'hubspot',
    target: 'contacts',
    connection_id: 'c-hs',
    status: 'succeeded',
    fields: { score: 'mymlflow_score', decision: 'mymlflow_decision' },
    control_pct: 10,
    counts: {
      rows_read: 100,
      opted_out: 4,
      control: 9,
      skipped: 2,
      to_write: 94,
      written: 93,
      failed: 1,
      cleared: 3,
    },
    errors: null,
    error_code: null,
    created_at: '2026-12-08T10:00:00Z',
    finished_at: '2026-12-08T10:01:00Z',
    ...over,
  };
}

function renderTab(props: Partial<React.ComponentProps<typeof CrmPushTab>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <CrmPushTab deploymentId="d-1" workspaceId="w-1" active canWrite defaultControlPct={10} {...props} />
    </QueryClientProvider>,
  );
}

describe('CrmPushTab', () => {
  beforeEach(() => {
    sendMock.mockReset();
    listMock.mockReset();
    cancelMock.mockReset();
    listMock.mockResolvedValue([]);
  });

  it('previews the counts and sample rows, then confirms with the previewed number', async () => {
    const user = userEvent.setup();
    sendMock.mockResolvedValueOnce(preview({ warnings: ['control_group_used_before'] }));
    renderTab();
    // Only CRM / store connections are offered.
    await screen.findByRole('option', { name: 'My HubSpot (hubspot)' });
    expect(screen.queryByRole('option', { name: /Warehouse/ })).toBeNull();
    expect((screen.getByRole('spinbutton') as HTMLInputElement).value).toBe('10');
    expect(screen.getByRole('button', { name: 'Preview' })).toBeDisabled();

    await user.selectOptions(screen.getByLabelText('Destination'), 'c-hs');
    await user.selectOptions(screen.getByLabelText('People to score'), 'ds-1');
    await user.type(screen.getByPlaceholderText('customer_id'), 'email');
    await user.click(screen.getByRole('checkbox', { name: /holds emails/ }));
    await user.click(screen.getByRole('button', { name: 'Preview' }));

    expect(sendMock).toHaveBeenCalledWith('d-1', {
      connection_id: 'c-hs',
      data_source_id: 'ds-1',
      target: 'contacts',
      id_column: 'email',
      id_property: 'email',
      control_pct: 10,
      dry_run: true,
    });
    expect(await screen.findByText('People to write')).toBeInTheDocument();
    expect(screen.getByText('94')).toBeInTheDocument();
    expect(screen.getByText('Left out (opted out)')).toBeInTheDocument();
    expect(screen.getByText('0.8123')).toBeInTheDocument();
    expect(screen.getByText(/used a control group and this one has none/)).toBeInTheDocument();

    sendMock.mockResolvedValueOnce(preview({ dry_run: false, run_id: 'r-9' }));
    await user.click(screen.getByRole('button', { name: 'Send to 94 people' }));
    await waitFor(() =>
      expect(sendMock).toHaveBeenLastCalledWith(
        'd-1',
        expect.objectContaining({ dry_run: false, confirm_write: 94, control_pct: 10 }),
      ),
    );
    expect(await screen.findByText('The push started. Follow it in the history.')).toBeInTheDocument();
    expect(screen.queryByText('People to write')).toBeNull();
  });

  it('changing a setting throws the preview away', async () => {
    const user = userEvent.setup();
    sendMock.mockResolvedValue(preview());
    renderTab();
    await screen.findByRole('option', { name: 'My HubSpot (hubspot)' });
    await user.selectOptions(screen.getByLabelText('Destination'), 'c-hs');
    await user.selectOptions(screen.getByLabelText('People to score'), 'ds-1');
    await user.type(screen.getByPlaceholderText('customer_id'), 'id');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByText('People to write');
    await user.type(screen.getByPlaceholderText('customer_id'), '2');
    expect(screen.queryByText('People to write')).toBeNull();
  });

  it('blocks a list over the safety maximum', async () => {
    const user = userEvent.setup();
    sendMock.mockResolvedValue(
      preview({ max_people: 50, counts: { rows_read: 90, opted_out: 0, control: 0, skipped: 0, to_write: 90 } }),
    );
    renderTab();
    await screen.findByRole('option', { name: 'My HubSpot (hubspot)' });
    await user.selectOptions(screen.getByLabelText('Destination'), 'c-hs');
    await user.selectOptions(screen.getByLabelText('People to score'), 'ds-1');
    await user.type(screen.getByPlaceholderText('customer_id'), 'id');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/over the limit of 50 people/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to 90 people' })).toBeDisabled();
  });

  it('shows the history with counts, emptied people and progress', async () => {
    listMock.mockResolvedValue([
      run(),
      run({
        id: 'r-2',
        status: 'running',
        counts: { rows_read: 10, opted_out: 0, control: 0, skipped: 0, to_write: 10, written: 4, failed: 0, progress: { done: 4, total: 10 } },
      }),
    ]);
    renderTab({ pollMs: 50 });
    expect(await screen.findByText('Done')).toBeInTheDocument();
    expect(screen.getAllByText('Emptied (opted out later)')).toHaveLength(2);
    expect(screen.getByText('93')).toBeInTheDocument();
    expect(screen.getByText('Sending')).toBeInTheDocument();
    expect(screen.getByText('4 of 10 people')).toBeInTheDocument();
  });

  it('cancels a running push', async () => {
    const user = userEvent.setup();
    listMock.mockResolvedValue([run({ status: 'running' })]);
    cancelMock.mockResolvedValue({ id: 'r-1', status: 'cancelling' });
    renderTab();
    await user.click(await screen.findByRole('button', { name: 'Cancel push' }));
    expect(cancelMock).toHaveBeenCalledWith('d-1', 'r-1');
  });

  it('offers no cancel on finished pushes or to viewers', async () => {
    listMock.mockResolvedValue([run({ status: 'running' }), run({ id: 'r-3', status: 'cancelled' })]);
    renderTab({ canWrite: false });
    expect(await screen.findByText('Cancelled')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cancel push' })).toBeNull();
  });

  it('is read only for viewers and for inactive deployments', async () => {
    const { unmount } = renderTab({ canWrite: false });
    expect(await screen.findByText(/Editors can send a list/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview' })).toBeNull();
    unmount();
    renderTab({ active: false });
    expect(await screen.findByText(/Only an active deployment/)).toBeInTheDocument();
  });

  it('speaks Spanish', async () => {
    await i18n.changeLanguage('es');
    renderTab();
    expect(await screen.findByText('Enviar a tu CRM o tienda')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Vista previa' })).toBeInTheDocument();
  });
});
