import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ActionDelivery, ActionDestination, ActionRule } from '@/api/types';
import { ActionsTab } from './ActionsTab';

const rulesMock = vi.fn();
const destinationsMock = vi.fn();
const deliveriesMock = vi.fn();
const retryMock = vi.fn();
const testRuleMock = vi.fn();
const testDestMock = vi.fn();
const createDestMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  actionsApi: {
    catalog: vi.fn().mockResolvedValue({ samples: {} }),
    rules: (id: string) => rulesMock(id),
    destinations: (id: string) => destinationsMock(id),
    deliveries: (id: string) => deliveriesMock(id),
    retry: (id: string) => retryMock(id),
    testRule: (id: string) => testRuleMock(id),
    testDestination: (id: string) => testDestMock(id),
    createDestination: (...a: unknown[]) => createDestMock(...a),
    patchRule: vi.fn(),
    patchDestination: vi.fn(),
    removeRule: vi.fn(),
    removeDestination: vi.fn(),
  },
  predSchedulesApi: {
    listForDeployment: vi.fn().mockResolvedValue([]),
    recipients: vi.fn().mockResolvedValue({ items: [], max: 10 }),
  },
}));

function rule(over: Partial<ActionRule> = {}): ActionRule {
  return {
    id: 'r-1',
    workspace_id: 'w-1',
    deployment_id: 'd-1',
    deployment_slug: 'churn',
    name: 'Customers to call',
    trigger: 'prediction.completed',
    condition: { column: 'probability_churn', op: '>=', value: 0.7, min_rows: 20 },
    condition_text: 'probability_churn >= 0.7',
    destination: { id: 'dest-1', name: 'Sales channel', kind: 'slack', enabled: true },
    template: null,
    sample_rows: 5,
    cooldown_minutes: 0,
    enabled: true,
    last_fired_at: null,
    last_status: null,
    created_at: '2026-12-06T10:00:00Z',
    ...over,
  };
}

function destination(over: Partial<ActionDestination> = {}): ActionDestination {
  return {
    id: 'dest-1',
    workspace_id: 'w-1',
    name: 'Sales channel',
    kind: 'slack',
    hint: 'hooks.slack.com',
    has_secret: false,
    enabled: true,
    created_at: null,
    ...over,
  };
}

function delivery(over: Partial<ActionDelivery> = {}): ActionDelivery {
  return {
    id: 'x-1',
    rule_id: 'r-1',
    rule_name: 'Customers to call',
    deployment_id: 'd-1',
    destination_kind: 'slack',
    event: 'prediction.completed',
    status: 'failed',
    attempts: 3,
    http_status: 503,
    error_code: 'action_http_error',
    error_params: { status: 503 },
    is_test: false,
    message: 'text',
    created_at: '2026-12-06T10:00:00Z',
    finished_at: null,
    retryable: true,
    ...over,
  };
}

function renderTab(props: { canWrite?: boolean; isAdmin?: boolean } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ActionsTab deploymentId="d-1" workspaceId="w-1" canWrite={props.canWrite ?? true} isAdmin={props.isAdmin ?? false} />
    </QueryClientProvider>,
  );
}

describe('ActionsTab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    rulesMock.mockResolvedValue([rule()]);
    destinationsMock.mockResolvedValue([destination()]);
    deliveriesMock.mockResolvedValue([delivery()]);
  });

  it('lists the rule as a sentence with its destination, and the failed delivery with a coded reason', async () => {
    renderTab();
    expect(await screen.findByText('Customers to call', { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText(/at least 20 rows have probability_churn >= 0.7/)).toBeInTheDocument();
    expect(screen.getAllByText(/Sales channel/).length).toBeGreaterThan(0);
    expect(await screen.findByText(/answered with error 503/)).toBeInTheDocument();
    expect(screen.getByText(/3 attempts/)).toBeInTheDocument();
  });

  it('retries a failed delivery', async () => {
    retryMock.mockResolvedValue(delivery({ status: 'sent', retryable: false }));
    renderTab();
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(retryMock).toHaveBeenCalledWith('x-1'));
  });

  it('sends a test event of a rule and says it was delivered', async () => {
    testRuleMock.mockResolvedValue(delivery({ status: 'sent', is_test: true, error_code: null }));
    renderTab();
    await userEvent.click(await screen.findByRole('button', { name: 'Send test event' }));
    await waitFor(() => expect(testRuleMock).toHaveBeenCalledWith('r-1'));
    expect(await screen.findByText('The test message was delivered.')).toBeInTheDocument();
  });

  it('shows viewers everything and nothing to change', async () => {
    renderTab({ canWrite: false });
    await screen.findByText(/at least 20 rows/);
    expect(screen.queryByRole('button', { name: 'New action' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Send test event' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add destination' })).toBeNull();
    expect(screen.getByText(/Editors can change them/)).toBeInTheDocument();
  });

  it('lets editors who are not admins use destinations but not add them', async () => {
    renderTab({ canWrite: true, isAdmin: false });
    expect(await screen.findByRole('button', { name: 'New action' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add destination' })).toBeNull();
  });

  it('shows the empty state', async () => {
    rulesMock.mockResolvedValue([]);
    deliveriesMock.mockResolvedValue([]);
    renderTab();
    expect(await screen.findByText('No actions yet')).toBeInTheDocument();
    expect(screen.getByText('Nothing has been sent yet.')).toBeInTheDocument();
  });

  it('admins test a destination and see the translated reason when it fails', async () => {
    testDestMock.mockResolvedValue({ ok: false, error_code: 'action_blocked', error_params: {}, http_status: null });
    renderTab({ isAdmin: true });
    await userEvent.click(await screen.findByRole('button', { name: 'Send test' }));
    await waitFor(() => expect(testDestMock).toHaveBeenCalledWith('dest-1'));
    expect(await screen.findByText(/private and internal addresses are blocked/)).toBeInTheDocument();
  });

  it('opens the destination form for admins and keeps the secret out of the list', async () => {
    createDestMock.mockResolvedValue(destination({ id: 'dest-2', kind: 'webhook', has_secret: true, signing_secret: 'whsec_abc' }));
    renderTab({ isAdmin: true });
    await userEvent.click(await screen.findByRole('button', { name: 'Add destination' }));
    await userEvent.type(screen.getByLabelText('Name'), 'My server');
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'webhook');
    await userEvent.type(screen.getByLabelText('Address that receives the POST'), 'https://example.com/hook');
    await userEvent.click(screen.getByRole('button', { name: 'Save destination' }));
    expect(await screen.findByText(/shown only once/)).toBeInTheDocument();
    expect(createDestMock).toHaveBeenCalledWith('w-1', expect.objectContaining({ kind: 'webhook', url: 'https://example.com/hook' }));
    expect(screen.getByDisplayValue('whsec_abc')).toBeInTheDocument();
  });
});
