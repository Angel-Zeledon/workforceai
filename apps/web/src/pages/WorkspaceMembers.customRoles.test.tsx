import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { WorkspaceMembers } from './WorkspaceMembers';
import { useAuthStore } from '@/state/auth';

const m = vi.hoisted(() => ({ list: vi.fn(), changeRole: vi.fn(), customRoles: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  membersApi: {
    list: (ws: string) => m.list(ws),
    invite: vi.fn(),
    changeRole: (ws: string, uid: string, body: unknown) => m.changeRole(ws, uid, body),
    remove: vi.fn(),
    customRoles: (ws: string) => m.customRoles(ws),
  },
}));

const NOW = '2026-11-01T00:00:00Z';
const ROLE = {
  id: 'cr1',
  name: 'Scientist (no deploy)',
  description: null,
  base_role: 'data_scientist',
  permissions: ['workspace.read', 'data.write'],
  member_count: 1,
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/members']}>
        <Routes>
          <Route path="/workspaces/:wsId/members" element={<WorkspaceMembers />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function setMe(id: string) {
  useAuthStore.setState({
    accessToken: 'token',
    user: { id, email: `${id}@example.com`, display_name: null, is_active: true, is_superuser: false, created_at: NOW },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  m.customRoles.mockResolvedValue([ROLE]);
  m.changeRole.mockResolvedValue({});
});

describe('<WorkspaceMembers> with custom roles', () => {
  it('offers custom roles next to the built-in ones and sends custom_role_id', async () => {
    setMe('admin');
    m.list.mockResolvedValue([
      { user_id: 'admin', email: 'admin@example.com', display_name: null, role: 'admin', is_active: true, created_at: NOW },
      { user_id: 'bob', email: 'bob@example.com', display_name: 'Bob', role: 'member', is_active: true, created_at: NOW },
    ]);
    mount();
    const select = await screen.findByLabelText(/change role for bob/i);
    await waitFor(() => expect(within(select).getByRole('option', { name: ROLE.name })).toBeInTheDocument());
    expect(within(select).getByRole('group', { name: 'Custom roles' })).toBeInTheDocument();
    expect(within(select).getByRole('option', { name: 'Analyst' })).toBeInTheDocument();
    await userEvent.selectOptions(select, `custom:${ROLE.id}`);
    await waitFor(() => expect(m.changeRole).toHaveBeenCalledWith('ws-1', 'bob', { custom_role_id: 'cr1' }));
    expect(m.customRoles).toHaveBeenCalledWith('ws-1');
  });

  it('shows a member who holds a custom role with it selected', async () => {
    setMe('admin');
    m.list.mockResolvedValue([
      { user_id: 'admin', email: 'admin@example.com', display_name: null, role: 'admin', is_active: true, created_at: NOW },
      {
        user_id: 'bob',
        email: 'bob@example.com',
        display_name: 'Bob',
        role: 'data_scientist',
        custom_role_id: 'cr1',
        custom_role_name: ROLE.name,
        is_active: true,
        created_at: NOW,
      },
    ]);
    mount();
    const select = (await screen.findByLabelText(/change role for bob/i)) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe('custom:cr1'));
    await userEvent.selectOptions(select, 'viewer');
    await waitFor(() => expect(m.changeRole).toHaveBeenCalledWith('ws-1', 'bob', { role: 'viewer' }));
  });

  it('read-only members see the custom role name and never load the role list', async () => {
    setMe('bob');
    m.list.mockResolvedValue([
      { user_id: 'admin', email: 'admin@example.com', display_name: null, role: 'admin', is_active: true, created_at: NOW },
      {
        user_id: 'bob',
        email: 'bob@example.com',
        display_name: 'Bob',
        role: 'data_scientist',
        custom_role_id: 'cr1',
        custom_role_name: ROLE.name,
        is_active: true,
        created_at: NOW,
      },
    ]);
    mount();
    expect(await screen.findByText(ROLE.name)).toBeInTheDocument();
    expect(m.customRoles).not.toHaveBeenCalled();
  });
});
