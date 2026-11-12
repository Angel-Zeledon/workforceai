import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { ProjectAccess, ProjectMember } from '@/api/types';
import { ProjectMembersSection } from './ProjectMembersSection';

const accessMock = vi.fn();
const listMock = vi.fn();
const grantMock = vi.fn();
const changeMock = vi.fn();
const removeMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  projectMembersApi: {
    access: (...a: unknown[]) => accessMock(...a),
    list: (...a: unknown[]) => listMock(...a),
    grant: (...a: unknown[]) => grantMock(...a),
    change: (...a: unknown[]) => changeMock(...a),
    remove: (...a: unknown[]) => removeMock(...a),
  },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>
  );
}

const m = (id: string, over: Partial<ProjectMember>): ProjectMember => ({
  user_id: id,
  email: `${id}@example.com`,
  display_name: id[0]!.toUpperCase() + id.slice(1),
  handle: id,
  workspace_role: 'member',
  explicit_role: null,
  role: 'editor',
  source: 'default',
  is_active: true,
  default_role: 'editor',
  workspace_read_only: false,
  ...over,
});

const MEMBERS = {
  default_role: 'editor',
  items: [
    m('admin', { workspace_role: 'admin', role: 'owner', source: 'workspace_admin' }),
    m('olive', { explicit_role: 'owner', role: 'owner', source: 'explicit' }),
    m('eddie', {}),
    m('vera', { explicit_role: 'viewer', role: 'viewer', source: 'explicit' }),
    m('wendy', {
      workspace_role: 'viewer',
      role: 'viewer',
      default_role: 'viewer',
      workspace_read_only: true,
    }),
  ],
};

function access(role: ProjectAccess['role']): ProjectAccess {
  return {
    project_id: 'p1',
    workspace_id: 'w1',
    role,
    can_edit: role !== 'viewer',
    can_manage: role === 'owner',
    default_role: 'editor',
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue(MEMBERS);
});

describe('<ProjectMembersSection>', () => {
  it('owners get role selects except for workspace admins', async () => {
    accessMock.mockResolvedValue(access('owner'));
    render(wrap(<ProjectMembersSection workspaceId="w1" projectId="p1" />));

    const adminRow = await screen.findByTestId('member-admin');
    expect(within(adminRow).queryByRole('combobox')).toBeNull();
    expect(within(adminRow).getByText('(workspace admin)')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /Eddie/ })).toHaveValue('default');
    expect(screen.getByRole('combobox', { name: /Vera/ })).toHaveValue('viewer');
  });

  it('grants, changes and drops explicit roles', async () => {
    accessMock.mockResolvedValue(access('owner'));
    grantMock.mockResolvedValue({});
    changeMock.mockResolvedValue({});
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap(<ProjectMembersSection workspaceId="w1" projectId="p1" />));

    await user.selectOptions(await screen.findByRole('combobox', { name: /Eddie/ }), 'viewer');
    expect(grantMock).toHaveBeenCalledWith('p1', { user_id: 'eddie', role: 'viewer' });

    await user.selectOptions(screen.getByRole('combobox', { name: /Vera/ }), 'editor');
    expect(changeMock).toHaveBeenCalledWith('p1', 'vera', 'editor');

    await user.selectOptions(screen.getByRole('combobox', { name: /Olive/ }), 'default');
    expect(removeMock).toHaveBeenCalledWith('p1', 'olive');
  });

  it('shows the real default and caps read-only workspace roles at viewer', async () => {
    accessMock.mockResolvedValue(access('owner'));
    render(wrap(<ProjectMembersSection workspaceId="w1" projectId="p1" />));

    const wendy = await screen.findByRole('combobox', { name: /Wendy/ });
    expect(within(wendy).getByRole('option', { name: 'Viewer (default)' })).toBeInTheDocument();
    expect(within(wendy).getByRole('option', { name: 'Editor' })).toBeDisabled();
    expect(within(wendy).getByRole('option', { name: 'Owner' })).toBeDisabled();
    const eddie = screen.getByRole('combobox', { name: /Eddie/ });
    expect(within(eddie).getByRole('option', { name: 'Editor (default)' })).toBeInTheDocument();
    expect(within(eddie).getByRole('option', { name: 'Owner' })).not.toBeDisabled();
  });

  it('is read-only for non-owners', async () => {
    accessMock.mockResolvedValue(access('editor'));
    render(wrap(<ProjectMembersSection workspaceId="w1" projectId="p1" />));

    expect(await screen.findByText(/Only project owners can change roles/)).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(within(screen.getByTestId('member-vera')).getByText('Viewer')).toBeInTheDocument();
  });

  it('explains private projects when the default is none', async () => {
    accessMock.mockResolvedValue({ ...access('owner'), default_role: 'none' });
    listMock.mockResolvedValue({ ...MEMBERS, default_role: 'none' });
    render(wrap(<ProjectMembersSection workspaceId="w1" projectId="p1" />));
    expect(await screen.findByText(/Projects are private on this instance/)).toBeInTheDocument();
  });
});
