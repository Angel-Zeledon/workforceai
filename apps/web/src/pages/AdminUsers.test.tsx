import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AdminUsers } from './AdminUsers';
import { useAuthStore } from '@/state/auth';

const listUsers = vi.fn();
const patchUser = vi.fn();

vi.mock('@/api/endpoints', () => ({
  adminApi: { listUsers: (a: unknown) => listUsers(a), patchUser: (...a: unknown[]) => patchUser(...a) },
}));
vi.mock('@/components/BackupRestoreCard', () => ({ BackupRestoreCard: () => null }));

const user = (id: string, email: string, sup: boolean) => ({
  id, email, display_name: null, is_active: true, is_superuser: sup, workspace_count: 1,
  created_at: new Date().toISOString(),
});

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({
    accessToken: 't', refreshToken: null,
    user: { id: 'me', email: 'me@x.com', display_name: 'Me', is_active: true, is_superuser: true, created_at: '' },
  });
  listUsers.mockResolvedValue({ items: [user('me', 'me@x.com', true), user('u2', 'bob@x.com', false)] });
});

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AdminUsers />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<AdminUsers>', () => {
  it('disables the superuser checkbox on your own row', async () => {
    mount();
    await screen.findAllByText('bob@x.com');
    const boxes = screen.getAllByRole('checkbox', { name: /toggle superuser/i });
    expect(boxes[0]).toBeDisabled();
    expect(boxes[1]).toBeEnabled();
  });

  it('asks for confirmation before promoting, and only then patches', async () => {
    patchUser.mockResolvedValue({});
    mount();
    await screen.findAllByText('bob@x.com');
    await userEvent.click(screen.getAllByRole('checkbox', { name: /toggle superuser/i })[1]);
    expect(patchUser).not.toHaveBeenCalled();
    expect(screen.getByText(/Make bob@x.com a superuser/, { selector: 'p' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(patchUser).toHaveBeenCalledWith('u2', { is_superuser: true }));
  });

  it('cancel leaves the user untouched', async () => {
    mount();
    await screen.findAllByText('bob@x.com');
    await userEvent.click(screen.getAllByRole('checkbox', { name: /toggle superuser/i })[1]);
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(patchUser).not.toHaveBeenCalled();
  });
});
