import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ApiKeysPanel } from './ApiKeysScreen';

const listMock = vi.fn();
const createMock = vi.fn();
const revokeMock = vi.fn();
const workspacesMock = vi.fn(() =>
  Promise.resolve([
    { id: 'w1', name: 'Sales' },
    { id: 'w2', name: 'Research' },
  ]),
);

vi.mock('@/api/endpoints', () => ({
  apiKeysApi: {
    list: () => listMock(),
    create: (body: unknown) => createMock(body),
    revoke: (id: string) => revokeMock(id),
  },
  workspacesApi: { list: () => workspacesMock() },
}));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('<ApiKeysPanel>', () => {
  it('renders empty state hint when user has no keys', async () => {
    listMock.mockResolvedValue([]);
    render(wrap(<ApiKeysPanel />));
    expect(await screen.findByText(/no api keys yet/i)).toBeInTheDocument();
  });

  it('can limit a key to one workspace and says so in the list', async () => {
    const created = {
      id: 'k-2',
      name: 'agent',
      prefix: 'pck_bound123',
      workspace_id: 'w2',
      scopes: ['read'],
      expires_at: null,
      last_used_at: null,
      revoked_at: null,
      created_at: new Date().toISOString(),
    };
    listMock.mockResolvedValue([created]);
    createMock.mockResolvedValue({ ...created, token: 'pck_bound123_secret' });
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    expect(await screen.findByText(/only research/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^name/i), 'agent');
    await user.selectOptions(screen.getByLabelText(/^workspace/i), 'w2');
    await user.click(screen.getByRole('button', { name: /create key/i }));
    await waitFor(() =>
      expect(createMock).toHaveBeenLastCalledWith(
        expect.objectContaining({ name: 'agent', workspace_id: 'w2', scopes: ['read'] }),
      ),
    );
  });

  it('create flow shows the one-time plaintext panel on success', async () => {
    listMock.mockResolvedValue([]);
    createMock.mockResolvedValue({
      id: 'k-1',
      name: 'ci-bot',
      prefix: 'pck_abcd1234',
      workspace_id: null,
      scopes: null,
      expires_at: null,
      last_used_at: null,
      revoked_at: null,
      created_at: new Date().toISOString(),
      token: 'pck_abcd1234_secret_plaintext_do_not_show_again',
    });
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    await user.type(screen.getByLabelText(/^name/i), 'ci-bot');
    await user.click(screen.getByRole('button', { name: /create key/i }));

    // One-time panel appears with plaintext + warning.
    expect(
      await screen.findByText(/api key created — copy it now/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/pck_abcd1234_secret_plaintext_do_not_show_again/),
    ).toBeInTheDocument();
    expect(screen.getByText(/never/i)).toBeInTheDocument();
    expect(createMock).toHaveBeenCalledWith({
      name: 'ci-bot',
      expires_in_days: null,
      scopes: ['read'],
    });
  });

  it('starts read-only and blocks submit when every scope is unchecked', async () => {
    listMock.mockResolvedValue([]);
    createMock.mockClear();
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    await user.type(screen.getByLabelText(/^name/i), 'ci-bot');
    const read = screen.getByRole('checkbox', { name: /^read/i });
    expect(read).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /^write/i })).not.toBeChecked();
    await user.click(read);
    expect(screen.getByText('Choose at least one permission.')).toBeInTheDocument();
    const submit = screen.getByRole('button', { name: /create key/i });
    expect(submit).toBeDisabled();
    await user.click(screen.getByRole('checkbox', { name: /^write/i }));
    expect(submit).toBeEnabled();
    await user.click(submit);
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith({
        name: 'ci-bot',
        expires_in_days: null,
        scopes: ['write'],
      }),
    );
  });

  it('shows Never for a key with no expiry', async () => {
    listMock.mockResolvedValue([
      {
        id: 'k1', name: 'n', prefix: 'pck_a', workspace_id: null, scopes: ['read'],
        expires_at: null, last_used_at: new Date().toISOString(), revoked_at: null,
        created_at: new Date().toISOString(),
      },
    ]);
    render(wrap(<ApiKeysPanel />));
    expect(await screen.findByText('Never')).toBeInTheDocument();
  });

  it('revokes through the app dialog, not window.confirm', async () => {
    const nativeConfirm = vi.spyOn(window, 'confirm');
    revokeMock.mockResolvedValue(undefined);
    listMock.mockResolvedValue([{
        id: 'k9', name: 'ci-token', prefix: 'pck_z', workspace_id: null, scopes: ['read'],
        expires_at: null, last_used_at: null, revoked_at: null,
        created_at: new Date().toISOString(),
      }]);
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    await user.click(await screen.findByRole('button', { name: 'Revoke' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/Revoke key "ci-token"/);
    expect(revokeMock).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(revokeMock).toHaveBeenCalledWith('k9'));
    expect(nativeConfirm).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('cancelling the revoke dialog keeps the key', async () => {
    listMock.mockResolvedValue([{
        id: 'k9', name: 'ci-token', prefix: 'pck_z', workspace_id: null, scopes: ['read'],
        expires_at: null, last_used_at: null, revoked_at: null,
        created_at: new Date().toISOString(),
      }]);
    revokeMock.mockClear();
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    await user.click(await screen.findByRole('button', { name: 'Revoke' }));
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    expect(revokeMock).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows a revoke failure inside the dialog', async () => {
    listMock.mockResolvedValue([{
        id: 'k9', name: 'ci-token', prefix: 'pck_z', workspace_id: null, scopes: ['read'],
        expires_at: null, last_used_at: null, revoked_at: null,
        created_at: new Date().toISOString(),
      }]);
    revokeMock.mockRejectedValue(new Error('boom'));
    const user = userEvent.setup();
    render(wrap(<ApiKeysPanel />));
    await user.click(await screen.findByRole('button', { name: 'Revoke' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Revoke' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it("renders active / revoked status from the key's revoked_at field", async () => {
    listMock.mockResolvedValue([
      {
        id: 'k1',
        name: 'my-laptop',
        prefix: 'pck_a',
        workspace_id: null,
        scopes: null,
        expires_at: null,
        last_used_at: null,
        revoked_at: null,
        created_at: new Date().toISOString(),
      },
      {
        id: 'k2',
        name: 'old-ci-token',
        prefix: 'pck_b',
        workspace_id: null,
        scopes: null,
        expires_at: null,
        last_used_at: null,
        revoked_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
      },
    ]);
    render(wrap(<ApiKeysPanel />));
    // Match on exact cell text to avoid collisions with key names.
    await waitFor(() =>
      expect(screen.getByText('active', { exact: true })).toBeInTheDocument(),
    );
    expect(screen.getByText('revoked', { exact: true })).toBeInTheDocument();
    // And the name column renders distinct names.
    expect(screen.getByText('my-laptop')).toBeInTheDocument();
    expect(screen.getByText('old-ci-token')).toBeInTheDocument();
  });
});
