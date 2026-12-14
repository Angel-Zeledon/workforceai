/** Agency mode on the project list: client filter, chip on cards, client field in the new-project dialog. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { WorkspaceDetail } from '@/pages/WorkspaceDetail';

const api = vi.hoisted(() => ({
  overview: vi.fn(),
  projList: vi.fn(),
  projCreate: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  agencyApi: { overview: api.overview },
  workspacesApi: { get: vi.fn().mockResolvedValue({ id: 'w1', name: 'Studio', description: null, created_at: '2026-01-02T10:00:00Z', created_by: 'u1' }), list: vi.fn().mockResolvedValue([]) },
  projectsApi: { list: api.projList, create: api.projCreate },
  membersApi: { list: vi.fn().mockResolvedValue([{ user_id: 'u1', email: 'me@example.com', display_name: 'Me', role: 'admin', is_active: true, created_at: '2026-01-01T00:00:00Z' }]) },
  experimentsApi: { list: vi.fn().mockResolvedValue([]) },
  pipelineSpecsApi: { listForProject: vi.fn().mockResolvedValue([]) },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  deploymentsApi: { list: vi.fn().mockResolvedValue([]) },
  runsApi: { listForExperiment: vi.fn().mockResolvedValue([]) },
  onboardingApi: { get: vi.fn().mockResolvedValue({ datasets: 0, pipelines: 0, runs: 0, succeeded_run_id: null, first_project_id: null, first_pipeline_spec_id: null }) },
  sampleDatasetsApi: { quickstart: vi.fn() },
  projectMembersApi: { access: vi.fn(), list: vi.fn(), grant: vi.fn(), change: vi.fn(), remove: vi.fn() },
}));
vi.mock('@/components/SampleDatasetsBrowserModal', () => ({ SampleDatasetsBrowserModal: () => null }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ isAdmin: true, isLoading: false, canWrite: true }),
}));

const project = (id: string, name: string, client_id: string | null) => ({
  id,
  workspace_id: 'w1',
  name,
  description: null,
  tags: [],
  created_at: '2026-01-02T10:00:00Z',
  created_by: 'u1',
  my_role: 'owner',
  client_id,
});
const acme = { id: 'c1', workspace_id: 'w1', name: 'Acme', contact_name: null, contact_email: null, brand_color: null, has_logo: false, logo_version: null, created_at: '2026-12-01T10:00:00Z', project_count: 1 };

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1']}>
        <Routes>
          <Route path="/workspaces/:id" element={<WorkspaceDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.overview.mockResolvedValue({ enabled: true, clients: [acme], agency: { name: null, show_prepared_by: false, has_logo: false, logo_version: null }, max_clients: 200 });
  api.projList.mockImplementation((_ws: string, clientId?: string) =>
    Promise.resolve(clientId === 'c1' ? [project('p1', 'Churn', 'c1')] : [project('p1', 'Churn', 'c1'), project('p2', 'Internal', null)]),
  );
});

describe('WorkspaceDetail agency mode', () => {
  it('shows the client chip and filters the list by client', async () => {
    setup();
    expect(await screen.findByText('Internal')).toBeInTheDocument();
    const select = await screen.findByLabelText(/client/i, { selector: 'select' });
    await userEvent.selectOptions(select, 'c1');
    await waitFor(() => expect(api.projList).toHaveBeenCalledWith('w1', 'c1'));
    await waitFor(() => expect(screen.queryByText('Internal')).not.toBeInTheDocument());
    expect(screen.getByText('Churn')).toBeInTheDocument();
    expect(screen.getAllByText('Acme').length).toBeGreaterThan(0);
  });

  it('hides the filter when the workspace has no clients', async () => {
    api.overview.mockResolvedValue({ enabled: true, clients: [], agency: { name: null, show_prepared_by: false, has_logo: false, logo_version: null }, max_clients: 200 });
    setup();
    expect(await screen.findByText('Internal')).toBeInTheDocument();
    expect(document.getElementById('client-filter')).toBeNull();
  });

  it('hides the filter when the plan has no agency mode', async () => {
    api.overview.mockResolvedValue({ enabled: false, clients: [], agency: null, max_clients: 200 });
    setup();
    expect(await screen.findByText('Internal')).toBeInTheDocument();
    expect(document.getElementById('client-filter')).toBeNull();
  });
});
