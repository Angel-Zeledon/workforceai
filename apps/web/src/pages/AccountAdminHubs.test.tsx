import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AccountSettings } from './AccountSettings';
import { AdminUsers } from './AdminUsers';
import { useAuthStore } from '@/state/auth';

const createKey = vi.fn();

vi.mock('@/api/endpoints', () => ({
  authApi: { getNotificationPrefs: () => new Promise(() => {}) },
  apiKeysApi: { list: () => Promise.resolve([]), create: (b: unknown) => createKey(b), revoke: vi.fn() },
  adminApi: { listUsers: () => Promise.resolve({ items: [] }) },
  auditApi: { listAdmin: () => Promise.resolve([]) },
  queueAdminApi: {
    queues: () => new Promise(() => {}),
    workers: () => new Promise(() => {}),
    system: () => new Promise(() => {}),
  },
  backupApi: {},
}));
vi.mock('@/components/BackupRestoreCard', () => ({ BackupRestoreCard: () => null }));

function mount(ui: React.ReactNode, url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function setUser(is_superuser: boolean) {
  useAuthStore.setState({
    accessToken: 't',
    refreshToken: null,
    user: { id: 'u1', email: 'a@b.co', display_name: 'A', is_active: true, is_superuser, created_at: '2026-01-01T00:00:00Z' },
  });
}

describe('Account hub', () => {
  beforeEach(() => {
    createKey.mockReset();
    setUser(false);
  });

  it('shows the profile tab by default and the API keys tab via ?tab=', async () => {
    mount(<AccountSettings />, '/account');
    expect(screen.getByRole('tab', { name: 'Profile' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('tab', { name: 'API keys' }));
    expect(await screen.findByRole('heading', { name: 'New API key' })).toBeInTheDocument();
  });

  it('opens on the API keys tab from the URL and hides the admin scope for non-superusers', async () => {
    mount(<AccountSettings />, '/account?tab=api-keys');
    expect(await screen.findByLabelText(/^predict \(/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/admin \(/)).not.toBeInTheDocument();
  });

  it('sends the chosen scopes, offering admin to superusers', async () => {
    setUser(true);
    createKey.mockResolvedValue({ id: 'k', name: 'ci', prefix: 'p', token: 'tok', scopes: ['predict', 'admin'] });
    mount(<AccountSettings />, '/account?tab=api-keys');
    await userEvent.type(await screen.findByLabelText(/^Name/), 'ci');
    await userEvent.click(screen.getByLabelText(/^predict \(/));
    await userEvent.click(screen.getByLabelText(/admin \(/));
    await userEvent.click(screen.getByRole('button', { name: 'Create key' }));
    await waitFor(() => expect(createKey).toHaveBeenCalledWith(expect.objectContaining({ name: 'ci', scopes: ['read', 'predict', 'admin'] })));
    expect(await screen.findByText(/X-API-Key/)).toBeInTheDocument();
  });
});

describe('Platform admin hub', () => {
  it('is superuser-only: anyone else gets the not-found page', () => {
    setUser(false);
    mount(<AdminUsers />, '/admin/users');
    expect(screen.getByText('Page not found')).toBeInTheDocument();
    expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  });

  it('switches between Users, Audit log and Queues tabs from the URL', async () => {
    setUser(true);
    mount(<AdminUsers />, '/admin/users?tab=queues');
    expect(screen.getByRole('tab', { name: 'Queues & workers' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('tab', { name: 'Audit log' }));
    expect(screen.getByRole('tab', { name: 'Audit log' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('tab', { name: 'Users' }));
    expect(screen.getByRole('tab', { name: 'Users' })).toHaveAttribute('aria-selected', 'true');
  });
});
