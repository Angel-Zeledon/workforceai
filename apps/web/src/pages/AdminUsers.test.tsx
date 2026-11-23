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

  it('searches on the server after a pause, and resets to the first page', async () => {
    mount();
    await screen.findAllByText('bob@x.com');
    await userEvent.type(screen.getByRole('searchbox', { name: /search users/i }), 'bob');
    await waitFor(() => {
      expect(listUsers).toHaveBeenLastCalledWith({ limit: 20, offset: 0, q: 'bob' });
    });
  });

  it('pages through more than 200 users with the server total', async () => {
    const many = Array.from({ length: 20 }, (_, i) => user(`x${i}`, `u${i}@x.com`, false));
    listUsers.mockResolvedValue({ items: many, total: 450 });
    mount();
    await screen.findAllByText('u0@x.com');
    expect(screen.getByText('1-20 of 450')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /next page/i }));
    await waitFor(() =>
      expect(listUsers).toHaveBeenLastCalledWith({ limit: 20, offset: 20, q: undefined }),
    );
  });

  it('tells you when a search matches nobody', async () => {
    listUsers.mockResolvedValue({ items: [], total: 0 });
    mount();
    await userEvent.type(screen.getByRole('searchbox', { name: /search users/i }), 'zzz');
    expect(await screen.findByText(/No users match "zzz"/)).toBeInTheDocument();
  });

  it('shows the not-found page to a non-superuser instead of an error card', () => {
    useAuthStore.setState({
      accessToken: 't', refreshToken: null,
      user: { id: 'me', email: 'me@x.com', display_name: 'Me', is_active: true, is_superuser: false, created_at: '' },
    });
    mount();
    expect(screen.getByText(/404/)).toBeInTheDocument();
    expect(listUsers).not.toHaveBeenCalled();
  });

  it('cancel leaves the user untouched', async () => {
    mount();
    await screen.findAllByText('bob@x.com');
    await userEvent.click(screen.getAllByRole('checkbox', { name: /toggle superuser/i })[1]);
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(patchUser).not.toHaveBeenCalled();
  });
});
