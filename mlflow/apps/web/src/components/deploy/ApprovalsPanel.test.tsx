import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ModelApproval } from '@/api/types';
import { ApprovalsPanel, PendingApprovalsCard } from './ApprovalsPanel';

const listDeployment = vi.fn();
const listWorkspace = vi.fn();
const approve = vi.fn();
const reject = vi.fn();
const requestAgain = vi.fn();

vi.mock('@/api/endpoints', () => ({
  approvalsApi: {
    listDeployment: (id: string) => listDeployment(id),
    listWorkspace: (ws: string, state: string) => listWorkspace(ws, state),
    approve: (id: string, reason?: string) => approve(id, reason),
    reject: (id: string, reason: string) => reject(id, reason),
    requestAgain: (id: string, note?: string) => requestAgain(id, note),
  },
}));

function approval(over: Partial<ModelApproval> = {}): ModelApproval {
  return {
    id: 'a-1',
    workspace_id: 'w-1',
    deployment_id: 'd-1',
    kind: 'go_live',
    state: 'pending',
    model_label: 'churn-v1',
    challenger_id: null,
    request_note: 'ready for Monday',
    requested_by: { id: 'u-1', name: 'Ana', email: 'ana@example.com' },
    decided_by: null,
    decided_at: null,
    decision_reason: null,
    created_at: '2026-12-07T10:00:00Z',
    can_decide: true,
    ...over,
  };
}

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listDeployment.mockResolvedValue([approval()]);
  listWorkspace.mockResolvedValue([approval()]);
  approve.mockResolvedValue(approval({ state: 'approved' }));
  reject.mockResolvedValue(approval({ state: 'rejected' }));
  requestAgain.mockResolvedValue(approval());
});

describe('ApprovalsPanel', () => {
  it('shows the pending banner and lets an approver approve', async () => {
    mount(<ApprovalsPanel deploymentId="d-1" status="pending_approval" canWrite />);
    expect(await screen.findByText(/not live yet/i)).toBeInTheDocument();
    expect(await screen.findByText(/Asked by Ana/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(approve).toHaveBeenCalledWith('a-1', undefined));
  });

  it('needs a reason of 3 characters to reject', async () => {
    mount(<ApprovalsPanel deploymentId="d-1" status="pending_approval" canWrite />);
    await userEvent.click(await screen.findByRole('button', { name: 'Reject' }));
    const dialog = screen.getByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Reject' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'no');
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText('Reason'), 'pe');
    await userEvent.click(confirm);
    await waitFor(() => expect(reject).toHaveBeenCalledWith('a-1', 'nope'));
  });

  it('hides the buttons when someone else must decide', async () => {
    listDeployment.mockResolvedValue([approval({ can_decide: false })]);
    mount(<ApprovalsPanel deploymentId="d-1" status="pending_approval" canWrite />);
    expect(await screen.findByText(/Someone else has to decide/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('lets the requester send a rejected endpoint again', async () => {
    listDeployment.mockResolvedValue([approval({ state: 'rejected', can_decide: false })]);
    mount(<ApprovalsPanel deploymentId="d-1" status="rejected" canWrite />);
    await userEvent.click(await screen.findByRole('button', { name: 'Send for approval again' }));
    await waitFor(() => expect(requestAgain).toHaveBeenCalledWith('d-1', undefined));
  });
});

describe('PendingApprovalsCard', () => {
  it('lists waiting requests with a link to the endpoint', async () => {
    mount(<PendingApprovalsCard workspaceId="w-1" />);
    expect(await screen.findByText('Waiting for your approval')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open endpoint' })).toHaveAttribute(
      'href',
      '/deployments/d-1?tab=approvals',
    );
  });

  it('renders nothing when nothing waits', async () => {
    listWorkspace.mockResolvedValue([]);
    const { container } = mount(<PendingApprovalsCard workspaceId="w-1" />);
    await waitFor(() => expect(listWorkspace).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
