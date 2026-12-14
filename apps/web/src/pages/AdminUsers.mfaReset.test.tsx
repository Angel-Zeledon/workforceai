import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AdminUsers } from './AdminUsers';
import { useAuthStore } from '@/state/auth';

const m = vi.hoisted(() => ({ listUsers: vi.fn(), resetMfa: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  adminApi: { listUsers: (a: unknown) => m.listUsers(a), patchUser: vi.fn(), resetMfa: (id: string) => m.resetMfa(id) },
}));
vi.mock('@/components/BackupRestoreCard', () => ({ BackupRestoreCard: () => null }));

const user = (id: string, email: string) => ({
  id,
  email,
  display_name: null,
  is_active: true,
  is_superuser: id === 'me',
  workspace_count: 1,
  created_at: '2026-01-01T00:00:00Z',
});

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({
    accessToken: 't',
    user: { id: 'me', email: 'me@x.com', display_name: 'Me', is_active: true, is_superuser: true, created_at: '' },
  });
  m.listUsers.mockResolvedValue({ items: [user('me', 'me@x.com'), user('u2', 'bob@x.com')] });
});

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AdminUsers />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<AdminUsers> two-step verification reset', () => {
  it('confirms, resets and reports how many factors were removed', async () => {
    m.resetMfa.mockResolvedValue({ removed_factors: 2 });
    mount();
    await screen.findAllByText('bob@x.com');
    expect(screen.queryByRole('button', { name: 'Reset two-step verification for me@x.com' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Reset two-step verification for bob@x.com' }));
    expect(m.resetMfa).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog', { name: 'Reset two-step verification for bob@x.com?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reset two-step' }));
    await waitFor(() => expect(m.resetMfa).toHaveBeenCalledWith('u2'));
    expect(await screen.findByText('Two-step verification reset for bob@x.com (2 factors removed).')).toBeInTheDocument();
  });

  it('keeps the dialog open with the error when the reset fails', async () => {
    m.resetMfa.mockRejectedValue({ response: { status: 404, data: { detail: 'x', code: 'user_not_found', params: {} } } });
    mount();
    await screen.findAllByText('bob@x.com');
    await userEvent.click(screen.getByRole('button', { name: 'Reset two-step verification for bob@x.com' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reset two-step' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });
});
