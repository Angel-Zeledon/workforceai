import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { AxiosError } from 'axios';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  agencyApi: {
    overview: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
    setLogo: vi.fn(),
    removeLogo: vi.fn(),
    logo: vi.fn(),
    putProfile: vi.fn(),
    setProfileLogo: vi.fn(),
    removeProfileLogo: vi.fn(),
    links: vi.fn(),
    createLink: vi.fn(),
    revokeLink: vi.fn(),
    usage: vi.fn(),
    usageCsv: vi.fn(),
  },
}));
const access = vi.hoisted(() => ({ value: { isAdmin: true, isLoading: false, canWrite: true } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => access.value }));

import { agencyApi } from '@/api/endpoints';
import { Clients } from '@/pages/Clients';

const acme = {
  id: 'c1',
  workspace_id: 'ws-1',
  name: 'Acme',
  contact_name: 'Ana',
  contact_email: 'ana@acme.test',
  brand_color: '#aa00bb',
  has_logo: false,
  logo_version: null,
  created_at: '2026-12-01T10:00:00Z',
  project_count: 2,
};
const overview = (over: Record<string, unknown> = {}) => ({
  enabled: true,
  clients: [acme],
  agency: { name: null, show_prepared_by: false, has_logo: false, logo_version: null },
  max_clients: 200,
  ...over,
});

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/clients']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/:tab" element={<Clients />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Clients settings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    access.value = { isAdmin: true, isLoading: false, canWrite: true };
    vi.mocked(agencyApi.overview).mockResolvedValue(overview());
    vi.mocked(agencyApi.usage).mockResolvedValue({ month: '2026-12', clients: [] });
    vi.mocked(agencyApi.links).mockResolvedValue([]);
  });

  it('lists clients with their project count', async () => {
    setup();
    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(screen.getByText(/2 projects/)).toBeInTheDocument();
  });

  it('offers Add client on an evaluation account and shows the limit notice at the cap', async () => {
    vi.mocked(agencyApi.create).mockRejectedValue(
      new AxiosError('conflict', 'ERR_BAD_REQUEST', undefined, undefined, {
        status: 409,
        data: { detail: { code: 'client_limit_reached', message: 'cap', max: 1 } },
      } as never),
    );
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Add client' }));
    await userEvent.type(screen.getByLabelText('Client name'), 'Bravo');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('link', { name: 'Buy a license' })).toBeInTheDocument();
    expect(screen.queryByText(/Team plan/)).not.toBeInTheDocument();
  });

  it('adds a client with a colour', async () => {
    vi.mocked(agencyApi.create).mockResolvedValue({ ...acme, id: 'c2', name: 'Bravo' });
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Add client' }));
    await userEvent.type(screen.getByLabelText('Client name'), 'Bravo');
    await userEvent.type(screen.getByLabelText('Colour code'), '#112233');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(agencyApi.create).toHaveBeenCalledWith('ws-1', {
        name: 'Bravo',
        contact_name: null,
        contact_email: null,
        brand_color: '#112233',
      }),
    );
  });

  it('blocks a bad colour before it reaches the server', async () => {
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Add client' }));
    await userEvent.type(screen.getByLabelText('Client name'), 'Bravo');
    await userEvent.type(screen.getByLabelText('Colour code'), 'red');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('creates a view link and shows its address once', async () => {
    vi.mocked(agencyApi.createLink).mockResolvedValue({
      id: 'l1',
      client_id: 'c1',
      label: 'CFO',
      created_at: null,
      expires_at: '2027-01-01T00:00:00Z',
      revoked_at: null,
      last_viewed_at: null,
      view_count: 0,
      active: true,
      token: 'tok',
      path: '/c/tok',
      url: 'https://app.test/c/tok',
    });
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'View links' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Create link' }));
    expect(await screen.findByDisplayValue('https://app.test/c/tok')).toBeInTheDocument();
    expect(agencyApi.createLink).toHaveBeenCalledWith('ws-1', 'c1', { label: '', expires_in_days: 30 });
  });

  it('hides management from non-admins', async () => {
    access.value = { isAdmin: false, isLoading: false, canWrite: true };
    setup();
    expect(await screen.findByText('Acme')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add client' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'View links' })).not.toBeInTheDocument();
    expect(agencyApi.usage).not.toHaveBeenCalled();
  });

  it('downloads the usage CSV for the chosen month', async () => {
    vi.mocked(agencyApi.usageCsv).mockResolvedValue(undefined);
    setup();
    await userEvent.click(await screen.findByRole('button', { name: 'Download CSV' }));
    await waitFor(() => expect(agencyApi.usageCsv).toHaveBeenCalledWith('ws-1', expect.stringMatching(/^\d{4}-\d{2}$/)));
  });
});
