import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingJob } from '@/pages/__fixtures__/training';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { TrainingJobs } from './TrainingJobs';

const listMock = vi.fn();
const access = { canWrite: true };

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingJobsApi: { list: (ws: string, opts: unknown) => listMock(ws, opts) },
}));
// Breadcrumb lookups stay pending: the trail shows its generic labels.
vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => new Promise(() => {}) },
  projectsApi: { get: () => new Promise(() => {}) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'editor', isLoading: false, isAdmin: false, canWrite: access.canWrite }),
}));

const PATH = '/workspaces/ws-1/projects/p1/training-jobs';

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[PATH]}>
          <Routes>
            <Route path="/workspaces/:wsId/projects/:projectId/training-jobs" element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  listMock.mockReset();
  access.canWrite = true;
});

describe('<TrainingJobs>', () => {
  it('lists the project jobs with status, code, GPU hours and a link to each', async () => {
    listMock.mockResolvedValue([
      trainingJob(),
      trainingJob({
        id: 'j2',
        name: 'from-zip',
        status: 'failed',
        source: { kind: 'upload', bundle_id: 'b1', subdir: null },
        gpu_hours: 0,
      }),
    ]);
    render(<TrainingJobs />, { wrapper: wrap() });
    const link = await screen.findByRole('link', { name: 'resnet-finetune' });
    expect(link).toHaveAttribute('href', `${PATH}/j1`);
    expect(listMock).toHaveBeenCalledWith('ws-1', { project_id: 'p1', status: '' });
    const table = screen.getByRole('region', { name: 'Training jobs of this project' });
    expect(within(table).getByText('running')).toBeInTheDocument();
    expect(within(table).getByText('failed')).toBeInTheDocument();
    expect(within(table).getByText('Git · main')).toBeInTheDocument();
    expect(within(table).getByText('Uploaded folder')).toBeInTheDocument();
    expect(within(table).getByText('2.5 h')).toBeInTheDocument();
    expect(within(table).getByText('0.0 h')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'New training job' })).toHaveAttribute('href', `${PATH}/new`);
  });

  it('shows an empty state with the call to action, hidden from viewers', async () => {
    listMock.mockResolvedValue([]);
    const { unmount } = render(<TrainingJobs />, { wrapper: wrap() });
    expect(await screen.findByText('No training jobs yet')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'New training job' }).length).toBeGreaterThan(0);
    unmount();
    access.canWrite = false;
    render(<TrainingJobs />, { wrapper: wrap() });
    expect(await screen.findByText('No training jobs yet')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'New training job' })).not.toBeInTheDocument();
  });

  it('renders every string through the catalogue', async () => {
    listMock.mockResolvedValue([trainingJob()]);
    renderPseudo(<TrainingJobs />, { wrapper: wrap() });
    expect(await screen.findByText(pseudo('running'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['resnet-finetune', /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}\s?[AP]M/],
    });
  });
});
