import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { AccessReport } from '@/api/access';
import { AccessPanel } from './AccessPanel';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  groups: vi.fn(),
  members: vi.fn(),
  grant: vi.fn(),
  setVisibility: vi.fn(),
  revoke: vi.fn(),
  transfer: vi.fn(),
}));

vi.mock('@/api/access', () => ({
  accessApi: {
    get: (...a: unknown[]) => m.get(...a),
    groups: (...a: unknown[]) => m.groups(...a),
    grant: (...a: unknown[]) => m.grant(...a),
    setVisibility: (...a: unknown[]) => m.setVisibility(...a),
    revoke: (...a: unknown[]) => m.revoke(...a),
    transfer: (...a: unknown[]) => m.transfer(...a),
  },
}));
vi.mock('@/api/endpoints', () => ({ membersApi: { list: (...a: unknown[]) => m.members(...a) } }));

const REPORT: AccessReport = {
  kind: 'dashboard',
  resource_id: 'd1',
  workspace_id: 'ws',
  visibility: 'restricted',
  owner: { user_id: 'u1', name: 'Olga Owner', email: 'olga@example.com' },
  grants: [
    { id: 'g1', principal_type: 'group', principal_id: 'grp', principal: 'Data team', role: 'viewer', granted_by: 'u1', created_at: '', members: 3 },
  ],
  people: [
    { user_id: 'u1', name: 'Olga Owner', email: 'olga@example.com', workspace_role: 'member', level: 'owner', via: [{ source: 'owner', level: 'owner' }] },
    { user_id: 'u2', name: 'Pat Peer', email: 'pat@example.com', workspace_role: 'member', level: 'viewer', via: [{ source: 'group:Data team', level: 'viewer' }] },
  ],
  truncated: false,
  public_links: { share_links: 1, embed_tokens: 0 },
  my_level: 'owner',
  can_manage: true,
  limited: false,
};

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.groups.mockResolvedValue({ items: [{ id: 'grp', name: 'Data team', description: null, member_count: 3, created_at: '' }], idp_groups: [], used: 1 });
  m.members.mockResolvedValue([{ user_id: 'u2', email: 'pat@example.com', display_name: 'Pat Peer' }]);
});

describe('<AccessPanel>', () => {
  it('shows who has access with the reason and lets the owner grant', async () => {
    m.get.mockResolvedValue(REPORT);
    m.grant.mockResolvedValue(REPORT);
    const user = userEvent.setup();
    render(<AccessPanel wsId="ws" kind="dashboard" resourceId="d1" open onClose={() => {}} />, { wrapper });
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText(/Pat Peer/)).toBeInTheDocument();
    expect(within(dialog).getByText('group Data team')).toBeInTheDocument();
    expect(within(dialog).getByText(/public link/)).toBeInTheDocument();
    await user.selectOptions(within(dialog).getByLabelText('Who'), 'u2');
    await user.selectOptions(within(dialog).getByLabelText('Access'), 'editor');
    await user.click(within(dialog).getByRole('button', { name: 'Give access' }));
    await waitFor(() =>
      expect(m.grant).toHaveBeenCalledWith('ws', 'dashboard', 'd1', { principal_type: 'user', principal_id: 'u2', role: 'editor' }),
    );
  });

  it('switches visibility', async () => {
    m.get.mockResolvedValue(REPORT);
    m.setVisibility.mockResolvedValue({ ...REPORT, visibility: 'workspace' });
    const user = userEvent.setup();
    render(<AccessPanel wsId="ws" kind="dashboard" resourceId="d1" open onClose={() => {}} />, { wrapper });
    await user.click(await screen.findByRole('radio', { name: 'Whole workspace' }));
    await waitFor(() => expect(m.setVisibility).toHaveBeenCalledWith('ws', 'dashboard', 'd1', 'workspace'));
  });

  it('gives a viewer the summary only, without the grant form', async () => {
    m.get.mockResolvedValue({ ...REPORT, my_level: 'viewer', can_manage: false, limited: true, people: [], grants: [] });
    render(<AccessPanel wsId="ws" kind="dashboard" resourceId="d1" open onClose={() => {}} />, { wrapper });
    expect(await screen.findByText(/Only editors and owners can see who else/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Give access' })).toBeNull();
    expect(screen.getByRole('radio', { name: 'Restricted' })).toBeDisabled();
  });
});
