/**
 * Polish G2: pages that cannot be opened say so (no endless "Loading"),
 * workspace/project rename + delete, read-only roles do not see create
 * actions, and the context switcher shows list errors with a retry.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { WorkspaceDetail } from '@/pages/WorkspaceDetail';
import { ProjectDetail } from '@/pages/ProjectDetail';
import { WorkspaceDangerZone } from '@/components/WorkspaceDangerZone';
import { ContextSwitcher } from '@/components/ContextSwitcher';
import { useAuthStore } from '@/state/auth';

const api = vi.hoisted(() => ({
  wsGet: vi.fn(),
  wsList: vi.fn(),
  wsUpdate: vi.fn(),
  wsRemove: vi.fn(),
  projList: vi.fn(),
  projGet: vi.fn(),
  projUpdate: vi.fn(),
  projRemove: vi.fn(),
  members: vi.fn(),
  experiments: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspacesApi: {
    get: api.wsGet,
    list: api.wsList,
    update: api.wsUpdate,
    remove: api.wsRemove,
  },
  projectsApi: {
    list: api.projList,
    get: api.projGet,
    update: api.projUpdate,
    remove: api.projRemove,
    create: vi.fn(),
  },
  membersApi: { list: api.members },
  experimentsApi: { list: api.experiments },
  pipelineSpecsApi: { listForProject: vi.fn().mockResolvedValue([]) },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  deploymentsApi: { list: vi.fn().mockResolvedValue([]) },
  runsApi: { listForExperiment: vi.fn().mockResolvedValue([]) },
  onboardingApi: { get: vi.fn().mockResolvedValue({ datasets: 0, pipelines: 0, runs: 0, succeeded_run_id: null, first_project_id: null, first_pipeline_spec_id: null }) },
  sampleDatasetsApi: { quickstart: vi.fn() },
  projectMembersApi: { access: vi.fn(), list: vi.fn(), grant: vi.fn(), change: vi.fn(), remove: vi.fn() },
}));
vi.mock('@/components/SampleDatasetsBrowserModal', () => ({ SampleDatasetsBrowserModal: () => null }));

const WS = { id: 'w1', name: 'Acme ML', description: null, created_at: '2026-01-02T10:00:00Z', created_by: 'u1' };
const PROJECT = {
  id: 'p1',
  workspace_id: 'w1',
  name: 'Churn',
  description: null,
  tags: [],
  created_at: '2026-01-02T10:00:00Z',
  created_by: 'u1',
  my_role: 'owner',
};
const member = (role: string) => [
  { user_id: 'u1', email: 'me@example.com', display_name: 'Me', role, is_active: true, created_at: '2026-01-01T00:00:00Z' },
];

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function at(path: string, route: string, element: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={element} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  useAuthStore.setState({
    accessToken: 't',
    refreshToken: null,
    user: { id: 'u1', email: 'me@example.com', display_name: 'Me', is_active: true, is_superuser: false, created_at: '2026-01-01T00:00:00Z' },
  });
  api.wsGet.mockResolvedValue(WS);
  api.wsList.mockResolvedValue([WS]);
  api.projList.mockResolvedValue([]);
  api.projGet.mockResolvedValue(PROJECT);
  api.members.mockResolvedValue(member('admin'));
  api.experiments.mockResolvedValue([]);
});

describe('workspace page', () => {
  it('shows an error with a way back when the workspace cannot be loaded', async () => {
    api.wsGet.mockRejectedValue(new Error('not a member of this workspace'));
    at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />);
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't open this workspace");
    expect(screen.getByText('not a member of this workspace')).toBeInTheDocument();
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('link', { name: 'Back to workspaces' }));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces');
  });

  it('offers creating projects to writers', async () => {
    at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />);
    expect(await screen.findByRole('button', { name: 'Create your first project' })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'New project' }).length).toBeGreaterThan(0);
  });

  it('hides create actions and explains read-only access to viewers', async () => {
    api.members.mockResolvedValue(member('viewer'));
    at('/workspaces/w1', '/workspaces/:id', <WorkspaceDetail />);
    expect(await screen.findByText('No projects to show')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'New project' })).not.toBeInTheDocument());
    expect(screen.queryByRole('button', { name: 'Create your first project' })).not.toBeInTheDocument();
    expect(screen.queryByText('Start from a use case')).not.toBeInTheDocument();
    expect(screen.queryByText('Get started')).not.toBeInTheDocument();
  });
});

describe('project page', () => {
  it('shows an error with a way back when the project cannot be loaded', async () => {
    api.projGet.mockRejectedValue(new Error('project not found'));
    at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />);
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't open this project");
    await userEvent.click(screen.getByRole('link', { name: 'Back to projects' }));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/w1');
  });

  it('lets an owner rename the project', async () => {
    api.projUpdate.mockResolvedValue({ ...PROJECT, name: 'Churn v2' });
    at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />);
    await userEvent.click(await screen.findByRole('button', { name: /more actions|tools|\.\.\./i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Rename project' }));
    const input = await screen.findByLabelText('Name');
    await userEvent.clear(input);
    await userEvent.type(input, 'Churn v2');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.projUpdate).toHaveBeenCalledWith('w1', 'p1', { name: 'Churn v2', description: null }));
  });

  it('asks for the project name before deleting and returns to the workspace', async () => {
    api.projRemove.mockResolvedValue(undefined);
    at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />);
    await userEvent.click(await screen.findByRole('button', { name: /more actions|tools|\.\.\./i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete project' }));
    const confirm = await screen.findByRole('button', { name: 'Delete project' });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Type "Churn" to confirm'), 'Churn');
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    await waitFor(() => expect(api.projRemove).toHaveBeenCalledWith('w1', 'p1'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces/w1');
  });

  it('does not offer rename or delete to editors', async () => {
    api.projGet.mockResolvedValue({ ...PROJECT, my_role: 'editor' });
    at('/workspaces/w1/projects/p1', '/workspaces/:wsId/projects/:projectId', <ProjectDetail />);
    await userEvent.click(await screen.findByRole('button', { name: /more actions|tools|\.\.\./i }));
    expect(await screen.findByRole('menuitem', { name: /Members and access/ })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Rename project' })).not.toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Delete project' })).not.toBeInTheDocument();
  });
});

describe('workspace danger zone', () => {
  it('is hidden for non-admins', async () => {
    api.members.mockResolvedValue(member('member'));
    at('/workspaces/w1/settings', '/workspaces/:wsId/settings', <WorkspaceDangerZone wsId="w1" />);
    await waitFor(() => expect(api.members).toHaveBeenCalled());
    expect(screen.queryByText('Delete this workspace')).not.toBeInTheDocument();
  });

  it('renames the workspace', async () => {
    api.wsUpdate.mockResolvedValue({ ...WS, name: 'Ventas' });
    at('/workspaces/w1/settings', '/workspaces/:wsId/settings', <WorkspaceDangerZone wsId="w1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Rename' }));
    const input = await screen.findByLabelText('Name');
    await userEvent.clear(input);
    await userEvent.type(input, 'Ventas');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.wsUpdate).toHaveBeenCalledWith('w1', { name: 'Ventas', description: null }));
  });

  it('deletes only after typing the name, then leaves for the workspace list', async () => {
    api.wsRemove.mockResolvedValue(undefined);
    at('/workspaces/w1/settings', '/workspaces/:wsId/settings', <WorkspaceDangerZone wsId="w1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete workspace' }));
    const confirm = (await screen.findAllByRole('button', { name: 'Delete workspace' })).at(-1)!;
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Type "Acme ML" to confirm'), 'Acme ML');
    await userEvent.click(confirm);
    await waitFor(() => expect(api.wsRemove).toHaveBeenCalledWith('w1'));
    expect(await screen.findByTestId('where')).toHaveTextContent('/workspaces');
  });
});

describe('context switcher', () => {
  const open = async () => {
    at('/workspaces/w1', '/workspaces/:id', <ContextSwitcher wsId="w1" workspaceName="Acme ML" variant="card" />);
    await userEvent.click(screen.getByRole('button', { name: /Switch project or workspace/ }));
  };

  it('offers "New project" to writers only', async () => {
    await open();
    expect(await screen.findByRole('link', { name: 'New project' })).toBeInTheDocument();
  });

  it('hides "New project" from viewers', async () => {
    api.members.mockResolvedValue(member('viewer'));
    await open();
    await screen.findByRole('link', { name: 'All projects' });
    await waitFor(() => expect(screen.queryByRole('link', { name: 'New project' })).not.toBeInTheDocument());
  });

  it('shows an error line with a retry when the project list fails', async () => {
    api.projList.mockRejectedValueOnce(new Error('boom'));
    await open();
    expect(await screen.findByText("Couldn't load the list.")).toBeInTheDocument();
    api.projList.mockResolvedValue([{ ...PROJECT, id: 'p9', name: 'Recovered' }]);
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('link', { name: 'Recovered' })).toBeInTheDocument();
  });
});
