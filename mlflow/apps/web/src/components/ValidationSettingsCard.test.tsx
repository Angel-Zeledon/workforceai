import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { ValidationSettingsCard } from './ValidationSettingsCard';

const settings = vi.fn();
const saveSettings = vi.fn();

vi.mock('@/api/endpoints', () => ({
  validationApi: {
    settings: (ws: string) => settings(ws),
    saveSettings: (ws: string, body: unknown) => saveSettings(ws, body),
  },
  membersApi: {
    list: () =>
      Promise.resolve([
        { user_id: 'u-1', email: 'ext@bank.com', display_name: 'Ext Reviewer', role: 'viewer', is_active: true, created_at: '' },
      ]),
  },
  projectsApi: { list: () => Promise.resolve([]) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ isAdmin: true, canWrite: true, isLoading: false }),
}));

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={['/workspaces/w-1/settings']}>
      <QueryClientProvider client={qc}>
        <Routes>
          <Route path="/workspaces/:wsId/settings" element={<ValidationSettingsCard />} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  settings.mockResolvedValue({ required: false, project_ids: [], validator_ids: [], validators: [] });
  saveSettings.mockResolvedValue({ required: true, project_ids: [], validator_ids: [], validators: [] });
});

describe('ValidationSettingsCard', () => {
  it('switches validation on', async () => {
    mount();
    await userEvent.click(await screen.findByRole('switch', { name: /Require independent validation/ }));
    await waitFor(() => expect(saveSettings).toHaveBeenCalledWith('w-1', { required: true }));
  });

  it('says when there are no validators yet', async () => {
    mount();
    expect(await screen.findByText('No validators yet.')).toBeInTheDocument();
  });
});
