import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { LLMSettings } from './LLMSettings';
import { useAuthStore } from '@/state/auth';

const getSettings = vi.fn();
const deleteSettings = vi.fn();
const upsertSettings = vi.fn();
const listMembers = vi.fn();

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    getSettings: (ws: string) => getSettings(ws),
    deleteSettings: (ws: string) => deleteSettings(ws),
    upsertSettings: (ws: string, body: unknown) => upsertSettings(ws, body),
    testConnection: vi.fn(),
  },
  membersApi: { list: (ws: string) => listMembers(ws) },
}));

const ROW = {
  id: 's1',
  workspace_id: 'ws-1',
  provider: 'anthropic',
  base_url: null,
  model_name: 'claude-sonnet-4-6',
  enabled: false,
  config: null,
  has_api_key: true,
  created_at: new Date().toISOString(),
  created_by: 'u1',
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/llm']}>
        <Routes>
          <Route path="/workspaces/:wsId/llm" element={<LLMSettings />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function signInAs(role: string) {
  useAuthStore.setState({
    user: { id: 'me', email: 'me@x.io', display_name: 'Me', is_superuser: false },
  } as never);
  listMembers.mockResolvedValue([{ user_id: 'me', role }]);
}

describe('<LLMSettings>', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getSettings.mockResolvedValue(ROW);
  });

  it('shows a saved-but-disabled provider as disabled with the key on file (X-1)', async () => {
    signInAs('admin');
    renderPage();
    expect(await screen.findByText('API key on file')).toBeInTheDocument();
    expect(screen.getByText('disabled')).toBeInTheDocument();
    expect(screen.queryByText('No API key on file')).not.toBeInTheDocument();
    // Disabled provider cannot be tested.
    expect(screen.getByRole('button', { name: 'Test connection' })).toBeDisabled();
  });

  it('is read-only for non-admins: no rotate/clear/save, form locked, explanation shown (X-5)', async () => {
    signInAs('data_scientist');
    renderPage();
    expect(await screen.findByText('API key on file')).toBeInTheDocument();
    expect(await screen.findByRole('note')).toHaveTextContent(/Only workspace admins/);
    expect(screen.queryByRole('button', { name: 'Rotate key' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Clear' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Model name/)).toBeDisabled();
  });

  it('clears through a confirmation dialog, never the native confirm (X-5)', async () => {
    signInAs('admin');
    deleteSettings.mockResolvedValue(undefined);
    const nativeConfirm = vi.spyOn(window, 'confirm');
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Clear' }));
    const dialog = await screen.findByRole('dialog', { name: 'Clear LLM settings?' });
    expect(deleteSettings).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Clear' }));
    await waitFor(() => expect(deleteSettings).toHaveBeenCalledWith('ws-1'));
    expect(nativeConfirm).not.toHaveBeenCalled();
  });
});
