import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  sharesApi: { listForWorkspace: vi.fn(), setEnabled: vi.fn(), revoke: vi.fn() },
}));
const access = vi.hoisted(() => ({ value: { isAdmin: true, isLoading: false, canWrite: true } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => access.value }));

import { sharesApi } from '@/api/endpoints';
import { PublicLinksCard } from '@/components/PublicLinksCard';

const item = {
  id: 'sh1',
  created_at: '2026-11-20T10:00:00Z',
  created_by: 'u1',
  expires_at: '2027-01-01T00:00:00Z',
  show_column_names: true,
  show_dataset_name: false,
  show_class_labels: false,
  include_all_models: false,
  status: 'ready' as const,
  charts: 4,
  pipeline_name: 'Churn',
  run_id: 'run-9',
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/integrations']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/:tab" element={<PublicLinksCard />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('PublicLinksCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    access.value = { isAdmin: true, isLoading: false, canWrite: true };
    vi.mocked(sharesApi.listForWorkspace).mockResolvedValue({
      sharing_enabled: true,
      max_active: 50,
      items: [item],
    });
    vi.mocked(sharesApi.setEnabled).mockResolvedValue({ public_sharing_enabled: false });
    vi.mocked(sharesApi.revoke).mockResolvedValue(undefined);
  });

  it('lists the links with their usage and links to the run', async () => {
    setup();
    expect(await screen.findByText('Churn')).toBeInTheDocument();
    expect(screen.getByText('1 of 50 in use')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the run' })).toHaveAttribute('href', '/runs/run-9');
  });

  it('turns public sharing off', async () => {
    setup();
    const sw = await screen.findByRole('switch', { name: 'Allow public links in this workspace' });
    expect(sw).toBeChecked();
    await userEvent.click(sw);
    await waitFor(() => expect(sharesApi.setEnabled).toHaveBeenCalledWith('ws-1', false));
  });

  it('turns one link off', async () => {
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off the link to Churn' }));
    await waitFor(() => expect(sharesApi.revoke).toHaveBeenCalledWith('sh1'));
  });

  it('is read-only information for non-admins and loads nothing', async () => {
    access.value = { isAdmin: false, isLoading: false, canWrite: true };
    setup();
    expect(await screen.findByText('Only workspace admins can change this.')).toBeInTheDocument();
    expect(sharesApi.listForWorkspace).not.toHaveBeenCalled();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
  });
});
