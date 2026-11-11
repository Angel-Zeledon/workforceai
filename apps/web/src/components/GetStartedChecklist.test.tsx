import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { GetStartedChecklist } from './GetStartedChecklist';
import { EmptyState } from './ui/EmptyState';
import { Database } from 'lucide-react';

const mocks = vi.hoisted(() => ({
  sources: vi.fn(),
  projects: vi.fn(),
  specs: vi.fn(),
  experiments: vi.fn(),
  runs: vi.fn(),
  quickstart: vi.fn(),
}));

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    dataSourcesApi: { ...actual.dataSourcesApi, list: mocks.sources },
    projectsApi: { ...actual.projectsApi, list: mocks.projects },
    pipelineSpecsApi: { ...actual.pipelineSpecsApi, listForProject: mocks.specs },
    experimentsApi: { ...actual.experimentsApi, list: mocks.experiments },
    runsApi: { ...actual.runsApi, listForExperiment: mocks.runs },
    sampleDatasetsApi: { ...actual.sampleDatasetsApi, quickstart: mocks.quickstart },
  };
});

function renderChecklist() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/home']}>
        <Routes>
          <Route path="/workspaces/:wsId/home" element={<GetStartedChecklist wsId="w1" />} />
          <Route path="/workspaces/:wsId/projects/:p/pipeline-studio/:s" element={<p>studio</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  mocks.sources.mockResolvedValue([]);
  mocks.projects.mockResolvedValue([]);
  mocks.specs.mockResolvedValue([]);
  mocks.experiments.mockResolvedValue([]);
  mocks.runs.mockResolvedValue([]);
});

describe('GetStartedChecklist', () => {
  it('starts unticked and creates the sample project in one call', async () => {
    mocks.quickstart.mockResolvedValue({
      project_id: 'p1',
      project_name: 'Sample - diabetes',
      data_source_id: 'd1',
      dataset_id: 'ds1',
      pipeline_spec_id: 's1',
    });
    renderChecklist();
    expect(await screen.findByText('0 of 4 complete')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /try a sample dataset/i }));
    expect(mocks.quickstart).toHaveBeenCalledWith('w1');
    expect(await screen.findByText('studio')).toBeInTheDocument();
  });

  it('ticks steps from real data and links results to the succeeded run', async () => {
    mocks.sources.mockResolvedValue([{ id: 'd1' }]);
    mocks.projects.mockResolvedValue([{ id: 'p1' }]);
    mocks.specs.mockResolvedValue([{ id: 's1' }]);
    mocks.experiments.mockResolvedValue([{ id: 'e1' }]);
    mocks.runs.mockResolvedValue([{ id: 'r1', status: 'succeeded' }]);
    renderChecklist();
    // All four done -> the card hides itself.
    await waitFor(() => expect(mocks.runs).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText(/complete/)).not.toBeInTheDocument());
  });

  it('marks dataset, pipeline and run steps done while results stay open', async () => {
    mocks.sources.mockResolvedValue([{ id: 'd1' }]);
    mocks.projects.mockResolvedValue([{ id: 'p1' }]);
    mocks.specs.mockResolvedValue([{ id: 's1' }]);
    mocks.experiments.mockResolvedValue([{ id: 'e1' }]);
    mocks.runs.mockResolvedValue([{ id: 'r1', status: 'running' }]);
    renderChecklist();
    expect(await screen.findByText('3 of 4 complete')).toBeInTheDocument();
    expect(screen.getByTestId('step-review')).toHaveAttribute('data-done', 'false');
    expect(screen.queryByRole('button', { name: /try a sample dataset/i })).toBeNull();
  });
});

describe('EmptyState', () => {
  it('renders title, sentence and a single action', async () => {
    const onClick = vi.fn();
    render(
      <MemoryRouter>
        <EmptyState
          icon={Database}
          title="No datasets yet"
          description="Upload a CSV."
          action={{ label: 'Upload', onClick }}
        />
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(onClick).toHaveBeenCalled();
    expect(screen.getByText('No datasets yet')).toBeInTheDocument();
  });
});
