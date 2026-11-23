import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Secrets } from './Secrets';

const listMock = vi.fn();
const createMock = vi.fn();
const deleteMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  secretsApi: {
    list: () => listMock(),
    create: (...a: unknown[]) => createMock(...a),
    delete: (...a: unknown[]) => deleteMock(...a),
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true }),
}));

const secret = {
  id: 's1',
  name: 'prod-pg',
  kind: 'db_password',
  last4: 'abcd',
  created_at: new Date().toISOString(),
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/secrets']}>
        <Routes>
          <Route path="/workspaces/:wsId/secrets" element={<Secrets />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue([secret]);
});

describe('<Secrets>', () => {
  it('shows the translated kind, not the raw enum value', async () => {
    mount();
    expect(await screen.findByText('Database password')).toBeInTheDocument();
    expect(screen.queryByText('db_password')).not.toBeInTheDocument();
  });

  it('deletes through the app dialog, not window.confirm', async () => {
    const nativeConfirm = vi.spyOn(window, 'confirm');
    deleteMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/prod-pg/);
    expect(deleteMock).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith('w1', 's1'));
    expect(nativeConfirm).not.toHaveBeenCalled();
  });

  it('shows a delete failure instead of swallowing it', async () => {
    deleteMock.mockRejectedValue(new Error('boom'));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it('shows a create failure through the shared error helper', async () => {
    createMock.mockRejectedValue(new Error('boom'));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'New secret' }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByPlaceholderText('prod-postgres-password'), 'k');
    await user.type(within(dialog).getByPlaceholderText('••••••••'), 'v');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(await within(dialog).findByText(/boom/)).toBeInTheDocument();
  });
});
