import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, render, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { PermissionCatalogue } from '@/api/types';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { WorkspaceRoles } from './WorkspaceRoles';

const m = vi.hoisted(() => ({
  catalogue: vi.fn(),
  mine: vi.fn(),
  create: vi.fn(),
  update: vi.fn(),
  remove: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspaceRolesApi: {
    catalogue: (ws: string) => m.catalogue(ws),
    myPermissions: (ws: string) => m.mine(ws),
    create: (ws: string, b: unknown) => m.create(ws, b),
    update: (ws: string, id: string, b: unknown) => m.update(ws, id, b),
    remove: (ws: string, id: string) => m.remove(ws, id),
  },
}));

const CATALOGUE: PermissionCatalogue = {
  permissions: [
    { key: 'workspace.read', tier: 'read' },
    { key: 'data.write', tier: 'write' },
    { key: 'deployment.manage', tier: 'operate' },
    { key: 'member.manage', tier: 'admin' },
  ],
  roles: [
    { role: 'owner', permissions: ['workspace.read', 'data.write', 'deployment.manage', 'member.manage'], assignable: false },
    { role: 'data_scientist', permissions: ['workspace.read', 'data.write', 'deployment.manage'], assignable: true },
    { role: 'viewer', permissions: ['workspace.read'], assignable: true },
  ],
  custom_roles: [
    {
      id: 'cr1',
      name: 'No deploy',
      description: 'Scientists who cannot ship',
      base_role: 'data_scientist',
      permissions: ['workspace.read', 'data.write'],
      member_count: 2,
    },
  ],
};

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/roles']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/:settingsTab" element={children} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
    );
  };
}

function apiError(status: number, code: string) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params: {} } } });
}

beforeEach(() => {
  vi.clearAllMocks();
  m.catalogue.mockResolvedValue(CATALOGUE);
  m.mine.mockResolvedValue({ role: 'admin', custom_role_id: null, permissions: ['workspace.read', 'member.manage'] });
});

describe('<WorkspaceRoles>', () => {
  it('shows the matrix from the catalogue', async () => {
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    const row = (await screen.findByRole('rowheader', { name: 'Deploy models' })).closest('tr')!;
    expect(within(row).getAllByText('Included')).toHaveLength(2);
    expect(within(row).getAllByText('Not included')).toHaveLength(1);
    expect(screen.getByText('Operate')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Owner' })).toBeInTheDocument();
  });

  it('lists custom roles with base role, permission and member counts', async () => {
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    expect(await screen.findByText('No deploy')).toBeInTheDocument();
    const row = screen.getByText('No deploy').closest('tr')!;
    expect(row).toHaveTextContent('Data scientist');
    expect(row).toHaveTextContent('2 permissions');
  });

  it('creates a custom role limited to the base role permissions', async () => {
    m.create.mockResolvedValue({ ...CATALOGUE.custom_roles[0], id: 'cr2', name: 'Readers' });
    const user = userEvent.setup();
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    await user.click(await screen.findByRole('button', { name: 'New custom role' }));
    const dialog = await screen.findByRole('dialog', { name: 'New custom role' });
    await user.type(within(dialog).getByLabelText('Name'), 'Readers');
    await user.selectOptions(within(dialog).getByLabelText(/Based on/), 'data_scientist');
    // Only the base role's permissions are offered; "see the workspace" is always on.
    expect(within(dialog).queryByRole('checkbox', { name: /Manage members/ })).toBeNull();
    expect(within(dialog).getByRole('checkbox', { name: /See the workspace/ })).toBeChecked();
    expect(within(dialog).getByRole('checkbox', { name: /See the workspace/ })).toBeDisabled();
    await user.click(within(dialog).getByRole('checkbox', { name: /Add and change data/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.create).toHaveBeenCalledWith('ws-1', {
        name: 'Readers',
        description: null,
        base_role: 'data_scientist',
        permissions: ['workspace.read', 'data.write'],
      }),
    );
  });

  it('drops permissions the new base role does not have', async () => {
    m.update.mockResolvedValue(CATALOGUE.custom_roles[0]);
    const user = userEvent.setup();
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    await user.click(await screen.findByRole('button', { name: 'Edit No deploy' }));
    const dialog = await screen.findByRole('dialog', { name: 'Edit No deploy' });
    await user.selectOptions(within(dialog).getByLabelText(/Based on/), 'viewer');
    expect(within(dialog).queryByRole('checkbox', { name: /Add and change data/ })).toBeNull();
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.update).toHaveBeenCalledWith('ws-1', 'cr1', expect.objectContaining({ base_role: 'viewer', permissions: ['workspace.read'] })),
    );
  });

  it('shows why a role in use cannot be deleted', async () => {
    m.remove.mockRejectedValue(apiError(409, 'custom_role_in_use'));
    const user = userEvent.setup();
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    await user.click(await screen.findByRole('button', { name: 'Delete No deploy' }));
    const dialog = await screen.findByRole('dialog', { name: 'Delete No deploy?' });
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
    expect(m.remove).toHaveBeenCalledWith('ws-1', 'cr1');
  });

  it('hides the editing actions without member.manage', async () => {
    m.mine.mockResolvedValue({ role: 'viewer', custom_role_id: null, permissions: ['workspace.read'] });
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    await screen.findByText('No deploy');
    expect(screen.queryByRole('button', { name: 'New custom role' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit No deploy' })).toBeNull();
  });

  it('shows an empty state and an error state', async () => {
    m.catalogue.mockResolvedValueOnce({ ...CATALOGUE, custom_roles: [] });
    const { unmount } = render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    expect(await screen.findByText(/No custom roles yet/)).toBeInTheDocument();
    unmount();
    m.catalogue.mockRejectedValueOnce(apiError(500, 'internal_error'));
    render(<WorkspaceRoles />, { wrapper: makeWrapper() });
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('renders every visible string through the catalogue', async () => {
    renderPseudo(<WorkspaceRoles />, { wrapper: makeWrapper() });
    await screen.findByText(pseudo('Custom roles'));
    await screen.findByText('No deploy');
    expectNoRawLiterals(document.body, { allow: ['No deploy', 'Scientists who cannot ship', '2'] });
  });
});
