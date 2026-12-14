import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { WorkspaceOwnership } from './WorkspaceOwnership';
import { TransferBanner } from './TransferBanner';
import { useAuthStore } from '@/state/auth';

const api = vi.hoisted(() => ({
  get: vi.fn(),
  impact: vi.fn(),
  propose: vi.fn(),
  cancel: vi.fn(),
  recover: vi.fn(),
  incoming: vi.fn(),
  accept: vi.fn(),
  decline: vi.fn(),
  members: vi.fn(),
  ws: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  ownershipApi: {
    get: api.get,
    impact: api.impact,
    propose: api.propose,
    cancel: api.cancel,
    recover: api.recover,
    incoming: api.incoming,
    accept: api.accept,
    decline: api.decline,
  },
  membersApi: { list: api.members },
  workspacesApi: { get: api.ws },
}));

const OWN = {
  owner_user_id: 'u1',
  owner_name: 'Ada',
  owner_email: 'ada@x.co',
  owner_active: true,
  you_are_owner: true,
  can_transfer: true,
  can_recover: false,
  pending: null,
};

function wrap(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({
    accessToken: 't',
    refreshToken: null,
    user: { id: 'u1', email: 'ada@x.co', display_name: 'Ada', is_active: true, is_superuser: false, created_at: '' },
  });
  api.ws.mockResolvedValue({ id: 'w1', name: 'Acme', description: null });
  api.members.mockResolvedValue([
    { user_id: 'u1', email: 'ada@x.co', display_name: 'Ada', role: 'admin', is_active: true, created_at: '' },
    { user_id: 'u2', email: 'bob@x.co', display_name: 'Bob', role: 'member', is_active: true, created_at: '' },
  ]);
  api.impact.mockResolvedValue({
    api_keys_to_revoke: [{ id: 'k1', name: 'ci', prefix: 'pck_a' }],
    connections_to_reconnect: [{ id: 'c1', name: 'warehouse', kind: 'postgres' }],
    secrets_to_replace: [],
    expires_in_days: 7,
  });
});

describe('WorkspaceOwnership', () => {
  it('requires reviewing the impact before sending the offer', async () => {
    api.get.mockResolvedValue(OWN);
    api.propose.mockResolvedValue({ id: 't1' });
    wrap(<WorkspaceOwnership wsId="w1" />);
    expect(await screen.findByText('You are the owner of this workspace.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Transfer ownership' }));
    await userEvent.selectOptions(await screen.findByLabelText('New owner (a member)'), 'u2');
    expect(await screen.findByText(/1 API key of yours/)).toBeInTheDocument();
    expect(screen.getByText('warehouse')).toBeInTheDocument();
    const send = screen.getByRole('button', { name: 'Send the offer' });
    expect(send).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: 'I reviewed this and want to send the offer' }));
    await userEvent.click(send);
    await waitFor(() =>
      expect(api.propose).toHaveBeenCalledWith('w1', {
        to_user_id: 'u2',
        leave_workspace: false,
        confirm_impact: true,
      }),
    );
  });

  it('invites by email when no member is chosen', async () => {
    api.get.mockResolvedValue(OWN);
    api.propose.mockResolvedValue({ id: 't1' });
    wrap(<WorkspaceOwnership wsId="w1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Transfer ownership' }));
    await userEvent.type(await screen.findByLabelText('Or invite by email'), 'dana@x.co');
    await userEvent.click(screen.getByRole('checkbox', { name: /Leave the workspace/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'I reviewed this and want to send the offer' }));
    await userEvent.click(screen.getByRole('button', { name: 'Send the offer' }));
    await waitFor(() =>
      expect(api.propose).toHaveBeenCalledWith('w1', {
        to_email: 'dana@x.co',
        leave_workspace: true,
        confirm_impact: true,
      }),
    );
  });

  it('shows a pending offer and lets the owner cancel it', async () => {
    api.get.mockResolvedValue({
      ...OWN,
      pending: { id: 't9', to_email: 'bob@x.co', expires_at: '2030-01-10T00:00:00Z', status: 'pending' },
    });
    api.cancel.mockResolvedValue(undefined);
    wrap(<WorkspaceOwnership wsId="w1" />);
    expect(await screen.findByText('Waiting for an answer')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Transfer ownership' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel the offer' }));
    await waitFor(() => expect(api.cancel).toHaveBeenCalledWith('w1', 't9'));
  });

  it('lets a superuser assign a new owner when the owner is gone, with a reason', async () => {
    useAuthStore.setState({
      user: { id: 'root', email: 'r@x.co', display_name: 'Root', is_active: true, is_superuser: true, created_at: '' },
    });
    api.get.mockResolvedValue({
      ...OWN,
      owner_active: false,
      owner_name: null,
      you_are_owner: false,
      can_transfer: false,
      can_recover: true,
    });
    api.recover.mockResolvedValue(OWN);
    wrap(<WorkspaceOwnership wsId="w1" />);
    expect(await screen.findByText("The owner's account is no longer active")).toBeInTheDocument();
    await userEvent.selectOptions(await screen.findByLabelText('New owner'), 'u2');
    const btn = screen.getByRole('button', { name: 'Assign owner' });
    await userEvent.type(screen.getByLabelText('Reason (kept in the audit log)'), 'short');
    expect(btn).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Reason (kept in the audit log)'), ' ticket 4411 owner left');
    await userEvent.click(btn);
    await waitFor(() =>
      expect(api.recover).toHaveBeenCalledWith('w1', { user_id: 'u2', reason: 'short ticket 4411 owner left' }),
    );
  });

  it('renders nothing for a plain member who cannot transfer', async () => {
    api.get.mockResolvedValue({ ...OWN, you_are_owner: false, can_transfer: false });
    wrap(<WorkspaceOwnership wsId="w1" />);
    expect(await screen.findByText('Owner: Ada')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Transfer ownership' })).not.toBeInTheDocument();
  });
});

describe('TransferBanner', () => {
  const OFFER = {
    id: 't1',
    workspace_id: 'w1',
    workspace_name: 'Acme',
    from_name: 'Ada',
    expires_at: '2030-01-10T00:00:00Z',
    status: 'pending',
  };

  it('stays hidden when nothing is waiting', async () => {
    api.incoming.mockResolvedValue([]);
    const { container } = wrap(<TransferBanner />);
    await waitFor(() => expect(api.incoming).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('accepts or declines the offer from any page', async () => {
    api.incoming.mockResolvedValue([OFFER]);
    api.accept.mockResolvedValue({ ...OFFER, status: 'accepted' });
    api.decline.mockResolvedValue({ ...OFFER, status: 'declined' });
    wrap(<TransferBanner />);
    expect(await screen.findByText(/Ada wants to make you the owner of Acme/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Accept' }));
    await waitFor(() => expect(api.accept).toHaveBeenCalledWith('t1'));
    await userEvent.click(screen.getByRole('button', { name: 'Decline' }));
    await waitFor(() => expect(api.decline).toHaveBeenCalledWith('t1'));
  });
});
